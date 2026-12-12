"""The manager starts with the files in an existing snapshot, or a local selection."""

from datetime import datetime
import os
from pathlib import Path
from threading import Event
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import catalog
import file_actions
import storage
from comparison import KINDS
from purpose import describe_file
from rules import CHECK


INK = '#15394e'
MUTED = '#506573'
TEAL = '#006a64'
MODES = {'added': '新增', 'grown': '变大', 'existing': '原有', 'all': '全部文件', 'selected': '已选'}
SIZES = {'全部大小': 0, '≥ 1 MiB': 1 << 20, '≥ 10 MiB': 10 << 20,
         '≥ 100 MiB': 100 << 20, '≥ 1 GiB': 1 << 30}
PAGE = 100


class Cancelled(Exception):
    pass


def label_time(stamp):
    return datetime.fromisoformat(stamp).strftime('%Y-%m-%d %H:%M:%S')


def change_text(item, size_text):
    kind = item.kind
    if kind == 'grown' or kind == 'shrunk':
        if item.before is not None:
            return ('+' if kind == 'grown' else '−') + size_text(abs(item.size - item.before))
    return {'current': '首次记录', 'unchanged': '原有', 'manual': '手动添加',
            'moved': '疑似移动'}.get(kind, KINDS.get(kind, '原有'))


def local_record(path):
    """Only describe a manual pick here. Preview checks the actual item on disk."""
    path = Path(path)
    if not path.is_absolute() or len(path.drive) != 2:
        raise ValueError('请选择本机磁盘上的文件。')
    info = path.lstat()
    owner = '本地文件'
    label = (owner, '手动选择', CHECK, '请核对原文件及引用。')
    purpose, decision, reason, action, evidence = describe_file('current', str(path)[3:], label)
    return catalog.FileRow(path=path, size=info.st_size, identifier=0, created=0, serial=0,
                           kind='manual', owner=owner, purpose=purpose, decision=decision,
                           reason=reason, action=action, evidence=evidence, before=None)


class FileView:
    def __init__(self, app, folder, base, drive, size_text):
        self.app, self.root, self.size = app, app.root, size_text
        self.initial, self.base = folder, base
        self.frame = tk.Frame(self.root, bg='white', padx=14, pady=6)
        self.library = self.folder = None
        self.started = self.can_cancel = self.closing = False
        self.abort = Event()
        self.mode, self.offset, self.total = 'all', 0, 0
        self.items, self.selected, self.finished = [], {}, set()
        self.controls = []
        self.drive = tk.StringVar(value=drive[:2])
        self.query = tk.StringVar()
        self.minimum = tk.StringVar(value='全部大小')
        self._toolbar()
        self._table()
        self._actions()

    def row(self, pady=3):
        line = tk.Frame(self.frame, bg='white')
        line.pack(fill='x', pady=pady)
        return line

    def label(self, parent, title='', color=MUTED, **options):
        return tk.Label(parent, text=title, font=self.app.font, fg=color, bg='white',
                        anchor='w', justify='left', **options)

    def button(self, parent, title, command, style='TButton', right=False):
        btn = ttk.Button(parent, text=title, command=command, style=style, width=-1)
        btn.pack(side='right' if right else 'left', padx=(4, 0) if right else (0, 4))
        self.controls.append(btn)
        return btn

    def _toolbar(self):
        row = self.row()
        drives = [d[:2] for d in os.listdrives() if storage.drive_type(d) in (2, 3)]
        drive = ttk.Combobox(row, textvariable=self.drive, values=drives, state='readonly',
                             font=self.app.font, width=4)
        drive.pack(side='left', padx=(0, 5))
        self.button(row, '扫描并对比', self.scan, 'Accent.TButton')
        self.button(row, '添加本地文件…', self.pick_files, right=True)
        self.button(row, '打开扫描目录…', self.pick_folder, right=True)
        self.history = ttk.Combobox(row, state='readonly', font=self.app.font, width=17)
        self.history.pack(side='left', fill='x', expand=True, padx=(9, 4))
        self.history.bind('<<ComboboxSelected>>', self.history_changed)
        self.controls.extend([drive, self.history])

        row = self.row()
        self.caption = self.label(row)
        self.caption.pack(side='left', fill='x', expand=True)
        self.cancel_button = ttk.Button(row, text='停止加载', command=self.cancel_loading)
        row = self.row()
        self.modes = {mode: self.button(row, title, lambda m=mode: self.filter(m))
                      for mode, title in MODES.items()}
        self.button(row, '查找', self.refresh, right=True)
        self.search = ttk.Entry(row, font=self.app.font, width=8, textvariable=self.query)
        self.search.pack(side='right', fill='x', expand=True, padx=(4, 0))
        self.search.bind('<Return>', lambda _: self.refresh())
        self.search.bind('<Escape>', lambda _: self.clear_filter())
        minimum = ttk.Combobox(row, values=list(SIZES), font=self.app.font, state='readonly',
                               width=10, textvariable=self.minimum)
        minimum.pack(side='right', padx=(6, 0))
        minimum.bind('<<ComboboxSelected>>', lambda _: self.refresh())
        self.controls.extend([self.search, minimum])

    def _table(self):
        table = tk.Frame(self.frame, bg='white')
        # Reserve the bottom controls before distributing remaining height to the list.
        self.table = table
        columns = [('mark', '选择', 54), ('name', '文件名', 225), ('size', '大小 ↓', 105),
                   ('delta', '变化', 113), ('decision', '处理建议', 117),
                   ('purpose', '文件用途', 172), ('path', '所在目录', 200)]
        self.tree = tree = ttk.Treeview(table, columns=[x[0] for x in columns], show='headings',
                                        selectmode='browse', height=1)
        for key, title, width in columns:
            anchor = 'center' if key == 'mark' else ('e' if key == 'size' else 'w')
            tree.heading(key, text=title, anchor=anchor)
            tree.column(key, width=width, minwidth=width, stretch=key in ('name', 'purpose', 'path'),
                        anchor=anchor)
        ybar = ttk.Scrollbar(table, orient='vertical', command=tree.yview)
        xbar = ttk.Scrollbar(table, orient='horizontal', command=tree.xview)
        tree.configure(yscrollcommand=ybar.set, xscrollcommand=xbar.set)
        xbar.pack(side='bottom', fill='x')
        ybar.pack(side='right', fill='y')
        tree.pack(expand=True, fill='both')
        tree.tag_configure('marked', background='#e4f5f0', foreground=TEAL)
        tree.tag_configure('done', foreground='#84959e')
        tree.tag_configure('odd', background='#f5f9fb')
        tree.bind('<<TreeviewSelect>>', self.details)
        tree.bind('<Button-1>', self.click)
        tree.bind('<space>', self.toggle_focus)
        self.controls.append(tree)
        self.empty = self.label(table, '正在查找本机历史扫描…', INK)

    def _actions(self):
        row = self.row(4)
        self.table.pack(before=row, fill='both', expand=True, pady=(4, 0))
        self.mark_page = self.button(row, '勾选本页', self.toggle_page)
        self.button(row, '重置筛选', self.clear_filter)
        self.next = self.button(row, '下一页', lambda: self.refresh(self.offset + PAGE), right=True)
        self.prev = self.button(row, '上一页', lambda: self.refresh(self.offset - PAGE), right=True)
        self.pages = self.label(row)
        self.pages.pack(side='left', padx=6)
        self.path = tk.StringVar()
        path = ttk.Entry(self.frame, textvariable=self.path, state='readonly', font=self.app.font)
        path.pack(fill='x', pady=(1, 4))
        self.explain = tk.Text(self.frame, height=3, bg='#edf5f5', fg=INK, padx=8, pady=4,
                               wrap='char', relief='flat', font=self.app.font, state='disabled')
        self.explain.pack(fill='x')
        row = self.row(5)
        self.clear_btn = self.button(row, '清空选择', self.clear_selection)
        self.trash = self.button(row, '预览移入回收站', lambda: self.preview(False),
                                 'Danger.TButton', right=True)
        self.move = self.button(row, '预览迁移…', lambda: self.preview(True),
                                'Accent.TButton', right=True)
        self.summary = self.label(row, color=TEAL)
        self.summary.pack(side='left', expand=True, fill='x', padx=6)

    def show(self):
        self.frame.pack(fill='both', expand=True, padx=22)
        self.app.controls = list(self.controls)
        if not self.started:
            self.started = True
            choices = self.histories(self.initial)
            self.display([], 0, 0)
            if choices:
                self.load(choices[0])
        else:
            self.histories(self.folder)
            self.buttons()

    def hide(self):
        self.frame.pack_forget()

    def dispose(self):
        if self.library:
            self.library.close()

    def histories(self, preferred=None):
        bases = [self.base] if self.base else [storage.reports_path(), storage.previous_reports()]
        options = catalog.discover([Path(p) for p in bases if p])
        if preferred:
            options = [Path(preferred)] + [p for p in options if p != Path(preferred)]
        self.choices = options
        self.history.configure(values=[p.name for p in options])
        if options:
            self.history.current(0)
        else:
            self.history.set('暂无扫描记录')
        return options

    def history_changed(self, _event):
        index = self.history.current()
        if index >= 0 and self.choices[index] != self.folder:
            self.load(self.choices[index])

    def pick_folder(self):
        path = filedialog.askdirectory(parent=self.root, mustexist=True,
                                       title='选择包含 scan.json 和 snapshot.jsonl.gz 的扫描目录')
        if path:
            self.load(Path(path))

    def pick_files(self):
        paths = filedialog.askopenfilenames(parent=self.root, title='选择本机已有文件（可多选）')
        if not paths:
            return
        try:
            items = [local_record(p) for p in paths]
        except (ValueError, OSError) as error:
            self.app.error(error)
            return
        for item in items:
            self.selected.setdefault(item.path, item)
        self.filter('selected')

    def replace_ok(self):
        if not self.selected or self.app.confirm('切换扫描记录', '切换会清空已勾选的列表，磁盘文件不会改变。继续吗？'):
            return True
        self.histories(self.folder)
        return False

    def scan(self):
        from drive_audit import scan_drive
        drive = self.drive.get()
        if not self.replace_ok():
            return
        # Do not index the temporary catalogue while scanning the same volume.
        self.dispose()
        self.library = self.folder = None
        self.clear_selection()
        self.mode = 'all'
        self.display([], 0, 0)
        self.app.run('正在扫描磁盘…', lambda cb: scan_drive(drive, self.base, progress=cb),
                     lambda folder: self.load(folder, replace=False))

    def load(self, folder, replace=True):
        if self.app.busy or (replace and not self.replace_ok()):
            return
        self.can_cancel = True
        self.abort.clear()
        self.cancel_button.pack(side='right')
        self.caption.configure(text=f'正在读取 {folder.name}，可停止加载后直接添加本地文件。')

        def load_index(cb):
            def update(note):
                if self.abort.is_set():
                    raise Cancelled()
                cb(note)
            return catalog.Catalog(folder, update)

        def loaded(index=None, error=None):
            self.can_cancel = False
            self.cancel_button.pack_forget()
            if self.abort.is_set() or error:
                if index:
                    index.close()
                if self.closing:
                    self.app.close()
                    return
                self.histories(self.folder)
                self.buttons()
                self.app.status.set('已取消加载。' if self.abort.is_set() else '无法读取扫描记录。')
                if error and not self.abort.is_set():
                    self.app.error(error)
                return
            self.dispose()
            self.library, self.folder = index, folder
            self.selected.clear()
            self.finished.clear()
            self.drive.set(index.meta['root'][:2])
            self.histories(folder)
            self.mode = 'added' if index.has_changes and index.counts['added'] else 'all'
            self.clear_filter()

        self.app.run('正在整理本次扫描的文件…', load_index, loaded, lambda e: loaded(error=e))

    def cancel_loading(self, close=False):
        self.closing = close or self.closing
        self.abort.set()
        self.app.status.set('正在停止加载…')

    def filter(self, mode):
        if self.app.busy:
            return
        self.mode = mode
        if mode == 'selected':
            self.clear_filter()
        else:
            self.refresh()

    def clear_filter(self):
        if self.app.busy:
            return
        self.minimum.set('全部大小')
        self.query.set('')
        self.refresh()

    def refresh(self, offset=0):
        if self.app.busy:
            return
        query = self.query.get().strip().strip('"')
        minimum, mode = SIZES[self.minimum.get()], self.mode
        offset = max(0, offset)
        if mode == 'selected':
            matches = [i for i in self.selected.values() if i.size >= minimum
                       and query.casefold() in (str(i.path) + ' ' + i.owner).casefold()]
            matches.sort(key=lambda item: -item.size)
            if offset >= len(matches):
                offset = 0
            self.display(matches[offset:offset + PAGE], len(matches), offset)
        elif self.library:
            self.app.run('正在查找文件…',
                         lambda _: self.library.page(mode, query, minimum, offset, PAGE),
                         lambda page: self.display(page[1], page[0], offset))
        else:
            self.display([], 0, 0)

    def display(self, items, total, offset):
        self.items, self.total, self.offset = items, total, offset
        self.tree.delete(*self.tree.get_children())
        for i, item in enumerate(items):
            self.tree.insert('', 'end', iid=str(i),
                             values=('', item.path.name, self.size(item.size), change_text(item, self.size),
                                     item.decision, item.purpose, str(item.path.parent)))
        self.tree.yview_moveto(0)
        if items:
            self.empty.place_forget()
            self.tree.selection_set('0')
            self.tree.focus('0')
        else:
            note = '没有匹配的文件，试试「全部文件」或重置筛选。'
            if self.mode == 'selected' and not self.selected:
                note = '还没有勾选文件。请在文件列表勾选，或直接添加本地文件。'
            elif not self.library and not self.selected:
                note = '选择盘符扫描已有文件，或直接添加本地文件。再次扫描后就能看到哪些是新增的。'
            self.empty.configure(text=note, wraplength=560)
            self.empty.place(relx=.5, rely=.55, anchor='center')
        self.buttons()
        self.details()

    def buttons(self):
        def enabled(button, ok):
            button.state(['!disabled' if ok else 'disabled'])

        counts = self.library.counts if self.library else {}
        for mode, button in self.modes.items():
            n = len(self.selected) if mode == 'selected' else counts.get(mode)
            # Keep widths stable for very large inventories.
            suffix = f' {n:,}' if n is not None and mode in ('added', 'grown', 'selected') else ''
            button.configure(style='Accent.TButton' if mode == self.mode else 'TButton',
                             text=MODES[mode] + suffix)
            enabled(button, mode == 'selected' or (self.library is not None and
                    (self.library.has_changes or mode in ('all', 'existing'))))
        if self.library:
            meta = self.library.meta
            stamp = label_time(meta['stamp'])
            context = '首次记录，可管理扫描前已有文件'
            if self.library.has_changes:
                context = '与此前扫描对比'
                if isinstance(meta.get('comparedTo'), str):
                    try:
                        context = '上次 ' + label_time(meta['comparedTo'])
                    except ValueError:
                        pass
            skip = f'   ·   跳过 {self.library.skipped:,} 个特殊名称' if self.library.skipped else ''
            self.caption.configure(text=f"{meta['root'][:2]}    {context}    /    本次 {stamp}"
                                        f"    ·    {self.library.count:,} 个文件{skip}")
        else:
            self.caption.configure(text='首次扫描即可管理已有文件，也可以直接从本机选择文件。')
        enabled(self.prev, self.offset > 0)
        enabled(self.next, self.offset + len(self.items) < self.total)
        self.pages.configure(text=f'{self.offset + bool(self.items):,}–{self.offset + len(self.items):,}'
                                  f'   /   {self.total:,} 个文件')
        self.marks()
        self.app.status.set('勾选左侧方框，跨页保留选择。可按文件名、完整路径或归属查找。')

    def marks(self):
        available = []
        for i, item in enumerate(self.items):
            done = item.path in self.finished and item.kind != 'manual'
            on = item.path in self.selected
            if not done:
                available.append(item.path)
            tag = 'done' if done else 'marked' if on else 'odd' if i % 2 else 'even'
            self.tree.item(str(i), tags=(tag,))
            self.tree.set(str(i), 'mark', '已处理' if done else '☑' if on else '☐')
        for button in (self.clear_btn, self.move, self.trash):
            button.state(['!disabled' if self.selected else 'disabled'])
        self.mark_page.state(['!disabled' if available else 'disabled'])
        self.mark_page.configure(text='取消本页' if available and all(p in self.selected for p in available)
                                 else '勾选本页')
        self.summary.configure(text=f'已选 {len(self.selected):,} 个文件    ·    '
                                    + self.size(sum(item.size for item in self.selected.values())))
        self.modes['selected'].configure(text=f'已选 {len(self.selected):,}')

    def details(self, _event=None):
        ids = self.tree.selection()
        item = self.items[int(ids[0])] if ids else None
        self.path.set(str(item.path) if item else '选中文件后，这里会显示完整路径和判断理由。')
        text = '首次扫描可以查找旧文件。新增只代表上次未见该路径，请确认用途后再处理。'
        if item:
            previous = '' if item.before is None else f'    上次 {self.size(item.before)}'
            text = (f'{item.owner}   ·   {item.purpose}   ·   {item.decision}{previous}\n'
                    f'{item.reason}  {item.action}\n判断依据为{item.evidence}。')
        self.explain.configure(state='normal')
        self.explain.delete('1.0', 'end')
        self.explain.insert('1.0', text)
        self.explain.configure(state='disabled')

    def click(self, event):
        iid = self.tree.identify_row(event.y)
        if iid and self.tree.identify_column(event.x) == '#1' and not self.app.busy:
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.toggle(self.items[int(iid)])
            return 'break'

    def toggle_focus(self, _event):
        if self.tree.selection() and not self.app.busy:
            self.toggle(self.items[int(self.tree.selection()[0])])
        return 'break'

    def toggle(self, item):
        if item.path in self.selected:
            del self.selected[item.path]
        elif item.path not in self.finished:
            self.selected[item.path] = item
        self.selection_changed()

    def toggle_page(self):
        items = [i for i in self.items if i.kind == 'manual' or i.path not in self.finished]
        if all(i.path in self.selected for i in items):
            for i in items:
                self.selected.pop(i.path, None)
        else:
            for i in items:
                self.selected.setdefault(i.path, i)
        self.selection_changed()

    def clear_selection(self):
        self.selected.clear()
        self.selection_changed()

    def selection_changed(self):
        if self.mode == 'selected':
            self.refresh(self.offset)
        else:
            self.marks()

    def preview(self, move):
        if self.app.busy or not self.selected:
            return
        target = None
        if move:
            directory = filedialog.askdirectory(parent=self.root, title='选择存放文件的上级文件夹',
                                                mustexist=True)
            if not directory:
                return
            target = Path(directory)
        rows = [item.path if item.kind == 'manual' else item for item in self.selected.values()]
        blocked = []
        self.app.run('正在检查文件是否仍与扫描一致、能否安全处理…',
                     lambda _: file_actions.preview(rows, target, blocked=blocked),
                     lambda plan: self.review(plan, blocked))

    def review(self, plan, blocked=()):
        move = plan and plan.target is not None
        title = '确认迁移' if move else '确认移入回收站'
        summary = f'{len(plan.files):,} 个文件，共 {self.size(plan.size)}' if plan else '本次无可处理文件'
        if not plan:
            title = '请核对文件'
        if blocked:
            summary += f'    ·    跳过 {len(blocked):,} 个文件'
        dialog = tk.Toplevel(self.root, bg='white', padx=18, pady=15)
        dialog.title('核对所选文件')
        dialog.transient(self.root)
        dialog.geometry(f'{max(620, min(860, self.root.winfo_width() - 20))}x490')
        dialog.minsize(620, 380)
        self.label(dialog, f'{title}    /    {summary}', INK).pack(fill='x')
        if move:
            self.label(dialog, '将按来源盘符和目录结构保存到以下新文件夹。', TEAL).pack(fill='x', pady=(6, 0))
            location = ttk.Entry(dialog, font=self.app.font)
            location.insert(0, str(plan.target))
            location.state(['readonly'])
            location.pack(fill='x', pady=(2, 5))
        buttons = tk.Frame(dialog, bg='white')
        buttons.pack(side='bottom', fill='x', pady=(12, 0))
        note = ('先复制并逐个校验 SHA-256，再把原件移入回收站。原路径和引用将失效，软件默认位置不变。'
                if move else '所选文件会离开原路径，可以在 Windows 回收站恢复。')
        if move and any(f.source.drive == plan.target.drive for f in plan.files):
            note += ' 有文件仍在同一个盘，盘内迁移不节省该盘空间。'
        note += ' 回收站仍占用源盘空间，请确认新位置可用后再自行决定何时清空。'
        if not plan:
            note = '文件均未改动。请核对下方原因，必要时重新扫描或通过所属应用管理。'
        warning = self.label(dialog, note, '#944514', wraplength=570)
        warning.pack(fill='x', side='bottom', pady=(6, 0))
        warning.bind('<Configure>', lambda e: warning.configure(wraplength=max(350, e.width - 5)))
        listing = tk.Text(dialog, height=8, font=self.app.font, bg='#f2f6f8', fg=INK,
                          relief='flat', wrap='char', padx=8, pady=6)
        scroll = ttk.Scrollbar(dialog, command=listing.yview)
        listing.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        listing.pack(fill='both', expand=True)
        if plan and blocked:
            listing.insert('end', '仅处理下方通过检查的文件，跳过的文件与原因列在末尾。\n\n')
        for n, file in enumerate(plan.files if plan else (), 1):
            listing.insert('end', f'{n}.  {file.source}   ·   {self.size(file.size)}\n')
            if move:
                listing.insert('end', f'     →  {file.target}\n')
        if blocked:
            listing.insert('end', '\n跳过以下文件，原件保持不变\n')
            for path, reason in blocked:
                listing.insert('end', (reason if str(path) in reason else f'{path}    {reason}') + '\n')
        listing.configure(state='disabled')

        def commit():
            dialog.destroy()
            self.app.run('正在复制、校验并回收原件…' if move else '正在移入回收站…',
                         lambda cb: file_actions.execute(plan, cb), self.completed)

        if plan:
            ttk.Button(buttons, text=f'{title}（{len(plan.files):,} 个）', command=commit,
                       style='Accent.TButton' if move else 'Danger.TButton').pack(side='right')
        cancel = ttk.Button(buttons, text='返回修改', command=dialog.destroy)
        cancel.pack(side='right', padx=10)
        dialog.bind('<Escape>', lambda _: dialog.destroy())
        dialog.grab_set()
        cancel.focus_set()

    def completed(self, result):
        for path in result.completed_paths:
            self.finished.add(path)
            self.selected.pop(path, None)
        self.selection_changed()
        text = f'已处理 {result.completed:,} 个文件。'
        if result.target:
            text += f'\n目标目录\n{result.target}'
        if result.completed:
            text += '\n原件已移入回收站。旧扫描保留原始记录，需要最新清单时请重新扫描。'
        if result.errors:
            text += '\n\n' + '\n'.join(result.errors[:5])
            if len(result.errors) > 5:
                text += f'\n另有 {len(result.errors) - 5} 条错误。请检查剩余选择。'
            messagebox.showwarning('操作未全部完成', text, parent=self.root)
        else:
            messagebox.showinfo('操作完成', text, parent=self.root)
        self.app.status.set('扫描记录未改写。重新扫描后可核对文件变化。')
