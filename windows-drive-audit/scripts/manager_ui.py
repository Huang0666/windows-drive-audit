"""Interactive file browser and specialized storage settings."""

from collections import deque
import os
from pathlib import Path
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import storage


NAVY = '#15394e'
TEAL = '#006a64'
MUTED = '#506573'
PAPER = '#f3f6f8'
TABS = {'files': '文件管理', 'hf': '模型缓存', 'codex': 'Codex 归档',
        'downloads': '下载与安装', 'reports': '扫描报告'}


def size_text(size):
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB'):
        if size < 1024 or unit == 'TiB':
            return f'{size:,.0f} B' if unit == 'B' else f'{size:,.2f} {unit}'
        size /= 1024


class Manager:
    def __init__(self, root, folder=None, base=None, drive='C:\\'):
        from file_view import FileView
        self.root = root
        self.busy = False
        self.ticket = None
        self.kind = 'files'
        root.title('文件与存储管理  ·  Windows Drive Audit')
        root.geometry(f'{min(1140, root.winfo_screenwidth()-40)}x{min(842, root.winfo_screenheight()-80)}')
        root.minsize(820, 590)
        root.configure(bg=PAPER)
        root.protocol('WM_DELETE_WINDOW', self.close)
        style = ttk.Style(root)
        style.theme_use('clam')
        self.font = ('Microsoft YaHei UI', 10)
        style.configure('.', font=self.font)
        style.configure('TButton', background='white', foreground=NAVY, padding=(9, 5),
                        bordercolor='#bdcdd6', focuscolor='#93c5c1')
        style.map('TButton', background=[('active', '#e5f3f2')])
        for name, color, hover in [('Accent', TEAL, '#00554f'), ('Danger', '#9e392e', '#802d23')]:
            style.configure(name + '.TButton', foreground='white', background=color,
                            bordercolor=color, lightcolor=color, darkcolor=color)
            style.map(name + '.TButton', background=[('disabled', MUTED), ('active', hover)])
        style.configure('TEntry', padding=6)
        style.map('TEntry', fieldbackground=[('readonly', '#f4f7fa')])
        style.configure('TCombobox', padding=5)
        style.configure('Horizontal.TProgressbar', background=TEAL, troughcolor='#dfe9ec')
        style.configure('Treeview', font=self.font, rowheight=max(29, round(root.winfo_fpixels('21p'))),
                        borderwidth=0, background='white', fieldbackground='white', foreground=NAVY)
        style.configure('Treeview.Heading', background='#e8f0f3', foreground=NAVY,
                        padding=(6, 6), relief='flat', font=(self.font[0], 10, 'bold'))
        style.map('Treeview', background=[('selected', '#cfece6')], foreground=[('selected', '#0b4242')])

        top = tk.Frame(root, bg=NAVY, padx=22, pady=8)
        top.pack(fill='x')
        tk.Label(top, text='文件与存储管理', font=(self.font[0], 15, 'bold'),
                 fg='white', bg=NAVY).pack(side='left')
        tk.Label(top, text='Windows Drive Audit    /    1.3', fg='#bbd6dd', bg=NAVY, font=self.font).pack(side='right')
        nav = self.row(root, pad=8, margin=18)
        self.tabs = {}
        for key, title in TABS.items():
            button = ttk.Button(nav, text=title, command=lambda k=key: self.show(k))
            button.pack(side='left', expand=True, fill='x', padx=4)
            self.tabs[key] = button

        footer = self.row(root, pad=5, margin=22)
        footer.pack_configure(side='bottom')
        self.indicator = ttk.Progressbar(footer, length=124, mode='indeterminate')
        self.status = tk.StringVar()
        self.status_line = tk.Label(footer, textvariable=self.status, fg=MUTED, font=self.font,
                                    anchor='w', bg=PAPER)
        self.status_line.pack(side='left', fill='x', expand=True)
        self.files = FileView(self, folder, base, drive, size_text)
        frame = self.settings = tk.Frame(root, bg='white')
        frame.pack(fill='both', expand=True, padx=22)
        canvas = self.canvas = tk.Canvas(frame, bg='white', highlightthickness=0)
        bar = ttk.Scrollbar(frame, orient='vertical', command=canvas.yview)
        bar.pack(side='right', fill='y')
        canvas.pack(side='left', fill='both', expand=True)
        canvas.configure(yscrollcommand=bar.set)
        self.body = tk.Frame(canvas, bg='white', padx=20, pady=12)
        panel = canvas.create_window(0, 0, window=self.body, anchor='nw')
        self.body.bind('<Configure>', lambda e: canvas.configure(scrollregion=canvas.bbox('all')))
        canvas.bind('<Configure>', lambda e: canvas.itemconfigure(panel, width=e.width))
        root.bind('<MouseWheel>', self.scroll)
        self.show('files')

    def scroll(self, event):
        if self.kind != 'files' and not isinstance(event.widget, ttk.Combobox) and self.canvas.yview() != (0., 1.):
            self.canvas.yview_scroll(-int(event.delta / 120), 'units')

    def row(self, parent=None, pad=5, margin=0):
        frame = tk.Frame(parent or self.body, bg=PAPER if parent else 'white')
        frame.pack(fill='x', padx=margin, pady=pad)
        return frame

    def text(self, value, heading=False, color=MUTED):
        label = tk.Label(self.body, text=value, anchor='w', justify='left', bg='white',
                         font=(self.font[0], 13, 'bold') if heading else self.font,
                         fg=NAVY if heading else color, wraplength=600)
        label.pack(fill='x', pady=3)
        label.bind('<Configure>', lambda e: label.configure(wraplength=max(250, e.width - 8)))

    def path(self, title, value, editable=False):
        row = self.row()
        tk.Label(row, text=title, anchor='w', width=10, bg='white', fg=NAVY, font=self.font).pack(side='left')
        field = ttk.Entry(row, font=self.font, width=20)
        field.insert(0, str(value))
        if not editable:
            field.state(['readonly'])
        field.pack(side='left', fill='x', expand=True)
        self.controls.append(field)
        return field

    def button(self, row, title, command, style='TButton'):
        button = ttk.Button(row, text=title, style=style, command=command)
        button.pack(side='left', padx=(0, 8))
        self.controls.append(button)
        return button

    def clear(self):
        for child in self.body.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)
        self.controls = []
        self.status.set('所有操作都在本机执行。扫描和预览不会移动文件。')
        for key, button in self.tabs.items():
            button.configure(style='Accent.TButton' if key == self.kind else 'TButton')
            button.state(['disabled' if self.ticket else '!disabled'])

    def show(self, kind):
        if self.busy or self.ticket:
            return
        self.kind = kind
        self.clear()
        try:
            if kind == 'files':
                self.settings.pack_forget()
                self.files.show()
                return
            self.files.hide()
            self.settings.pack(fill='both', expand=True, padx=22)
            if kind == 'downloads':
                self.downloads()
            elif kind == 'reports':
                self.reports()
            else:
                self.migration()
        except (ValueError, OSError) as error:
            self.text(str(error), color='#9e392e')

    def migration(self):
        future_only = False
        if self.kind == 'hf':
            self.source = storage.hub_path()
            future_only = not os.path.lexists(self.source)
            self.text('设置 Hugging Face Hub 下载位置' if future_only else '迁移 Hugging Face Hub 缓存', True)
            if future_only:
                self.text('尚未找到当前缓存目录。可在首次下载前设置新的用户级 HF_HUB_CACHE，无需移动任何文件。')
            else:
                self.text('复制并核验模型等缓存，随后更新当前用户的 HF_HUB_CACHE。原件保留，登录凭据与其他缓存不动。')
            self.path('当前缓存', self.source)
        else:
            self.text('归档已完成的 Codex 成果', True)
            self.text('只选择一个已完成的可视化子目录，或项目中的 outputs 及其子目录。不会变更 Codex 全局设置、会话或后续项目的保存位置。')
            self.source = None
            self.path('可视化根目录', storage.visuals_path())
            self.path('项目根目录', storage.projects_path())
            row = self.row()
            self.button(row, '选择可视化子目录…', lambda: self.pick_source(storage.visuals_path()))
            self.button(row, '选择项目成果…', lambda: self.pick_source(storage.projects_path()))
            self.selected = self.path('选中目录', '请先在上方选择成果目录')
        drives = storage.drives()
        choices = {f'{name}   可用 {size_text(free)}': Path(name + os.sep) for name, free in drives}
        row = self.row(pad=8)
        combo = ttk.Combobox(row, values=list(choices), width=27, state='readonly', font=self.font)
        combo.set('按可用空间选择目标盘')
        combo.pack(side='left', padx=(0, 8))
        combo.bind('<<ComboboxSelected>>', lambda e: self.set_target(choices[combo.get()]))
        self.controls.append(combo)
        self.button(row, '选择上级文件夹…', self.pick_parent)
        self.target = self.path('新目录', '', editable=True)
        self.text('目标须在本地固定 NTFS 磁盘上。请选择已有的上级目录，程序会建议一个新的子目录名，可直接编辑完整路径。')
        if self.kind == 'hf':
            self.text('切换后请重启终端和相关应用。必要时注销并重新登录。自行指定缓存目录的应用可能仍使用原位置。')
        else:
            self.text('在新盘创建后续项目，可减少工作成果占用系统盘。移除原件会使以前的文件链接失效。')
        if future_only:
            self.button(self.row(pad=10), '设置今后的下载位置…', self.future_hub, 'Accent.TButton')
        else:
            self.button(self.row(pad=10), '预览迁移方案', self.preview, 'Accent.TButton')

    def future_hub(self):
        path = self.target.get().strip()
        if not path:
            messagebox.showinfo('请选择新目录', '请先选择今后存放模型和数据集的目录。', parent=self.root)
            return
        target = Path(path)
        if self.confirm('更改 Hugging Face Hub 下载位置',
                        f'请先停止下载并关闭相关程序。将当前用户的 HF_HUB_CACHE 设置为以下路径？\n\n{target}\n\n'
                        '不会移动或删除文件。设置后请重启应用与终端，必要时重新登录 Windows。'):
            self.run('正在设置下载位置', lambda _: storage.set_future_hub(target), self.done)

    def pick_source(self, base):
        selected = filedialog.askdirectory(parent=self.root, initialdir=str(base), mustexist=True,
                                           title='选择已完成的单个成果目录')
        if selected:
            self.source = Path(selected)
            self.selected.state(['!readonly'])
            self.selected.delete(0, 'end')
            self.selected.insert(0, selected)
            self.selected.state(['readonly'])
            self.selected.xview_moveto(1)
            self.target.delete(0, 'end')

    def pick_parent(self):
        chosen = filedialog.askdirectory(parent=self.root, mustexist=True, title='选择目标的上级文件夹')
        if chosen:
            self.set_target(Path(chosen))

    def set_target(self, parent):
        if not self.source:
            self.status.set('请先选择要归档的 Codex 成果目录。')
            return
        name = 'HuggingFace-Hub' if self.kind == 'hf' else 'Codex-' + self.source.name
        self.target.delete(0, 'end')
        self.target.insert(0, str(parent / name))
        self.target.xview_moveto(1)

    def preview(self):
        path = self.target.get().strip()
        if not self.source or not path:
            messagebox.showinfo('请选择目录', '请先指定来源和新目录。', parent=self.root)
            return
        kind, source, target = self.kind, self.source, Path(path)
        self.run('正在检查目录和可用空间', lambda _: storage.preview(kind, source, target), self.review)

    def review(self, plan):
        self.clear()
        self.text('预览迁移方案', True)
        self.path('原目录', plan.source)
        self.path('新目录', plan.target)
        self.text(f'{plan.count:,} 个文件    ·    预计复制 {size_text(plan.size)}    ·    目标盘可用 {size_text(plan.free)}', True)
        self.text(f'普通文件按路径合计 {size_text(plan.logical)}，另统计到 {plan.links:,} 个链接或重复路径。')
        if plan.source.drive.casefold() == plan.target.drive.casefold():
            self.text('来源与目标位于同一盘。若要为当前盘腾出空间，请返回选择其他盘。', color='#97410f')
        if plan.incomplete:
            self.text(f'发现 {plan.incomplete:,} 个未完成的下载，请先核对下载任务是否结束。', color='#97410f')
        self.text('复制并校验后会保留原目录。确认新位置能正常使用，再单独决定是否释放原目录空间。')
        if self.kind == 'hf':
            self.text('核验成功后仅设置用户级 HF_HUB_CACHE。重启应用后请测试常用模型。')
        else:
            self.text('这里只归档所选成果。移除原目录会使已有链接失效，不会自动更新引用。')
        row = self.row(pad=12)
        self.button(row, '确认并开始…', lambda: self.start(plan), 'Accent.TButton')
        self.button(row, '返回修改', lambda: self.show(self.kind))

    def start(self, plan):
        action = '复制、核验并更改 HF_HUB_CACHE' if self.kind == 'hf' else '复制并核验成果'
        if self.confirm('确认迁移', f'我已停止相关下载、写入和使用该目录的应用。\n\n{plan.source}\n→ {plan.target}\n\n是否{action}并保留原件？'):
            self.run('正在复制和核验', lambda cb: storage.migrate(plan, cb), self.copied)

    def copied(self, ticket):
        self.ticket = ticket
        self.clear()
        self.text('已核验副本，原件仍在', True)
        self.path('原目录', ticket.source)
        self.path('新目录', ticket.target)
        self.text(ticket.note)
        self.text('请确认副本可用，再关闭相关程序。释放时会复核新旧目录，如内容变化会停止操作。')
        self.text('关闭窗口或结束后将保留原件。本次的释放和撤销入口不会保留到下一次启动。', color='#97410f')
        row = self.row(pad=10)
        self.button(row, '打开副本', self.open_target)
        self.button(row, '保留原件并结束', self.finish, 'Accent.TButton')
        if self.kind == 'hf':
            self.button(row, '恢复原缓存设置…', self.revert)
        self.button(self.row(), '释放原目录空间…', self.release, 'Danger.TButton')
        self.status.set('尚未删除原件。请先验证新位置。')

    def open_target(self):
        try:
            if not self.ticket.target.is_dir():
                raise ValueError('副本目录已不在原位置。')
            os.startfile(self.ticket.target)
        except (OSError, ValueError) as error:
            self.error(error)

    def release(self):
        ticket = self.ticket
        warning = ('请确认所有应用都能从新位置读取模型，且旧目录已停止使用。' if self.kind == 'hf'
                   else '原文件链接会失效，请确认已检查副本和项目引用。')
        if self.confirm('永久移除原件', f'{warning}\n\n重新核验后将永久删除原件\n{ticket.source}\n\n保留副本\n{ticket.target}\n\n此操作无法撤销。确定继续吗？'):
            self.run('正在重新核验并释放空间', lambda cb: storage.release(ticket, cb), self.done)

    def revert(self):
        ticket = self.ticket
        if self.confirm('恢复原缓存设置', '恢复迁移前的 HF_HUB_CACHE 设置并保留两份文件？恢复后请重启相关应用。'):
            self.run('正在恢复原缓存设置', lambda cb: storage.revert(ticket, cb), self.done)

    def finish(self):
        if self.confirm('保留原件', '结束后将保留两份文件及当前设置。本次迁移的释放和撤销入口将关闭，确定结束吗？'):
            self.ticket = None
            self.show(self.kind)

    def done(self, message):
        self.ticket = None
        messagebox.showinfo('操作完成', message, parent=self.root)
        self.show(self.kind)

    def downloads(self):
        self.text('Windows 下载文件夹', True)
        self.path('当前目录', storage.downloads_path())
        self.text('打开属性，在「位置」页选择「移动」，为下载文件单独建一个文件夹。确认新路径后由 Windows 询问是否一起移动已有文件。')
        self.button(self.row(), '打开下载文件夹属性', self.open_properties, 'Accent.TButton')
        self.text('浏览器下载位置', True)
        self.text('将对应地址复制到浏览器地址栏，在下载设置中更改路径，或开启每次下载前询问保存位置。')
        for name, url in [('Edge', 'edge://settings/downloads'), ('Chrome', 'chrome://settings/downloads')]:
            row = self.path(name, url).master
            self.button(row, '复制地址', lambda value=url: self.copy(value))
        self.text('安装软件时', True)
        self.text('下载目录只决定安装包放在哪里。安装时如有自定义选项，请另选安装盘。已安装的程序请通过应用自身或 Windows 的移动入口处理。')

    def open_properties(self):
        try:
            storage.downloads_properties()
        except (OSError, ValueError) as error:
            self.error(error)

    def copy(self, value):
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self.status.set('地址已复制，请在对应浏览器的地址栏中粘贴。')

    def reports(self):
        self.text('更改今后扫描报告的保存位置', True)
        self.path('当前目录', storage.reports_path())
        self.text('报告和快照可能包含个人路径、文件名及软件信息。请选择自己的本地目录，避开共享或自动同步的文件夹。')
        self.text('旧报告仍在原处。下次扫描若找不到可用的历史记录，将建立新基线。命令行指定的 --output-dir 优先。')
        self.button(self.row(pad=10), '选择新报告目录…', self.choose_reports, 'Accent.TButton')

    def choose_reports(self):
        folder = filedialog.askdirectory(parent=self.root, title='选择今后存放扫描报告的文件夹', mustexist=True)
        if folder and self.confirm('更改报告位置', f'今后默认将扫描报告保存到以下目录？\n\n{folder}\n\n原有报告不会移动。'):
            self.run('正在保存设置', lambda _: storage.save_reports(Path(folder)),
                     lambda _: self.done('已更新默认报告位置。'))

    def confirm(self, title, text):
        return messagebox.askyesno(title, text, default='no', icon='warning', parent=self.root)

    def error(self, error):
        messagebox.showerror('操作未完成', str(error), parent=self.root)

    def run(self, status, operation, complete, failed=None):
        """Run one operation at a time, forwarding only the latest progress to Tk."""
        if self.busy:
            return
        self.busy = True
        controls = [w for w in [*self.controls, *self.tabs.values()] if not w.instate(['disabled'])]
        for widget in controls:
            widget.state(['disabled'])
        self.status.set(status)
        self.indicator.pack(side='right', before=self.status_line)
        self.indicator.start(14)
        messages = deque(maxlen=1)
        result = []

        def worker():
            try:
                result.append((True, operation(messages.append)))
            except Exception as error:
                result.append((False, error))

        def poll():
            if messages:
                self.status.set(messages[-1])
            if not result:
                self.root.after(100, poll)
                return
            self.indicator.stop()
            self.indicator.pack_forget()
            self.busy = False
            for widget in controls:
                if widget.winfo_exists():
                    widget.state(['!disabled'])
            ok, value = result[0]
            self.status.set('操作完成' if ok else '操作未完成，请核对提示。')
            if ok:
                complete(value)
            elif failed:
                failed(value)
            else:
                self.error(value)
                if self.ticket and not self.ticket.active:
                    self.ticket = None
                    self.show(self.kind)

        Thread(target=worker).start()
        self.root.after(100, poll)

    def close(self):
        if self.busy:
            if self.files.can_cancel:
                self.files.cancel_loading(close=True)
                return
            messagebox.showinfo('操作进行中', '请等待当前操作完成后再关闭。', parent=self.root)
            return
        if self.ticket and not self.confirm('关闭窗口', '将保留原件、副本及当前设置。本次释放和撤销入口将关闭，确定退出吗？'):
            return
        self.files.dispose()
        self.root.destroy()


def main(folder=None, base=None, drive='C:\\'):
    root = tk.Tk()
    Manager(root, folder, base, drive)
    root.mainloop()
    return 0
