#!/usr/bin/python3
"""Unprivileged desktop provisioning UI; only the fixed helper runs as root."""
import os
import queue
import subprocess
import threading
try:
    import tkinter as tk
    from tkinter import ttk
except ImportError:
    tk = ttk = None  # Optional on headless servers.

HELPER = '/usr/sbin/nexoit-agent-configure'
PKEXEC = '/usr/bin/pkexec'


def submit_code(code):
    """Do not expose the installation code in argv, environment or logs."""
    if not code.startswith('NEXO1.') or not 6 < len(code) <= 100000:
        return 2
    if not os.path.isfile(PKEXEC):
        return 126
    try:
        result = subprocess.run([PKEXEC, '--disable-internal-agent', HELPER, '--stdin'],
                                input=code, text=True, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=180, check=False)
        return result.returncode
    except subprocess.TimeoutExpired:
        return 124
    except OSError:
        return 126


class Installer:
    def __init__(self, root):
        self.root = root
        self.results = queue.Queue()
        self.busy = False
        self.code = tk.StringVar()
        self.show_code = tk.BooleanVar()
        self.status = tk.StringVar(value='Cole o código de instalação gerado no painel.')
        root.title('NexoIT | Configurar agente')
        root.minsize(600, 420)
        root.geometry('640x440')
        root.configure(bg='#f6f7fa')
        style = ttk.Style(root)
        style.theme_use('clam')
        style.configure('TFrame', background='#f6f7fa')
        style.configure('TLabel', background='#f6f7fa', foreground='#27313d')
        style.configure('Title.TLabel', font=('Sans', 20, 'bold'), foreground='#27313d')
        style.configure('Muted.TLabel', foreground='#536174')
        style.configure('TCheckbutton', background='#f6f7fa')
        style.configure('Primary.TButton', background='#303b54', foreground='white', padding=(15, 9))
        style.map('Primary.TButton', background=[('active', '#43516e'), ('disabled', '#a8b0bd')])
        style.configure('TButton', padding=(12, 8))
        frame = ttk.Frame(root, padding=28)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='NexoIT', style='Title.TLabel').pack(anchor='w')
        ttk.Label(frame, text='Agente de inventário • Linux', style='Muted.TLabel').pack(anchor='w', pady=(3, 24))
        ttk.Label(frame, text='Código de instalação').pack(anchor='w')
        self.entry = ttk.Entry(frame, textvariable=self.code, show='*')
        self.entry.pack(fill='x', pady=(5, 8), ipady=6)
        ttk.Checkbutton(frame, text='Mostrar código', variable=self.show_code,
                        command=lambda: self.entry.configure(show='' if self.show_code.get() else '*')).pack(anchor='w')
        ttk.Label(frame, text='O código inclui URL, token e certificado. Não compartilhe.',
                  style='Muted.TLabel', wraplength=520).pack(anchor='w', pady=(10, 14))
        self.status_label = ttk.Label(frame, textvariable=self.status, wraplength=520, justify='left')
        self.status_label.pack(fill='x', pady=(0, 8))
        self.progress = ttk.Progressbar(frame, mode='indeterminate')
        self.progress.pack(fill='x')
        actions = ttk.Frame(frame)
        actions.pack(side='bottom', fill='x', pady=(16, 0))
        self.close = ttk.Button(actions, text='Fechar', command=self.close_window)
        self.close.pack(side='right')
        self.apply = ttk.Button(actions, text='Configurar e enviar', style='Primary.TButton', command=self.start)
        self.apply.pack(side='right', padx=(0, 8))
        self.entry.focus_set()
        root.protocol('WM_DELETE_WINDOW', self.close_window)

    def close_window(self):
        if not self.busy:
            self.code.set('')
            self.root.destroy()

    def start(self):
        code = self.code.get().strip()
        if not code.startswith('NEXO1.') or not 6 < len(code) <= 100000:
            self.status.set('Código inválido. Copie o código completo no painel.')
            return
        self.busy = True
        self.entry.configure(state='disabled')
        self.apply.configure(state='disabled')
        self.close.configure(state='disabled')
        self.status.set('Autorize a configuração e aguarde a primeira coleta...')
        self.progress.start(12)
        threading.Thread(target=lambda: self.results.put(submit_code(code)), daemon=True).start()
        self.root.after(150, self.poll)

    def poll(self):
        try:
            result = self.results.get_nowait()
        except queue.Empty:
            self.root.after(150, self.poll)
            return
        self.busy = False
        self.progress.stop()
        self.close.configure(state='normal')
        if result in (0, 3):
            self.entry.configure(state='normal')
            self.code.set('')
            self.entry.configure(state='disabled')
            if result == 0:
                self.status_label.configure(foreground='#17683e')
                self.status.set('Inventário recebido com sucesso! Pode fechar esta janela. O agente continuará em segundo plano.')
            else:
                self.status_label.configure(foreground='#94600c')
                self.status.set('Configuração salva, mas o primeiro envio falhou. O agente tentará a cada 15 minutos. Você pode fechar.')
            return
        self.entry.configure(state='normal')
        self.apply.configure(state='normal')
        self.status_label.configure(foreground='#a83243')
        messages = {2: 'Código inválido. Copie um código novo no painel.',
                    4: 'Falha ao configurar o serviço. Consulte o administrador.',
                    126: 'Autorização cancelada ou indisponível. Tente novamente.',
                    127: 'Autorização negada ou indisponível. Tente novamente.',
                    124: 'Tempo limite atingido. Confira o dispositivo no painel antes de tentar novamente.'}
        self.status.set(messages.get(result, 'Não foi possível concluir. Confira o serviço ou tente novamente.'))


def main():
    if os.geteuid() == 0:
        raise SystemExit('Abra o aplicativo como usuário normal; a autorização é solicitada quando necessário.')
    if tk is None:
        raise SystemExit('Instale python3-tk ou use sudo nexoit-agent-configure.')
    root = tk.Tk()
    Installer(root)
    root.mainloop()


if __name__ == '__main__':
    main()
