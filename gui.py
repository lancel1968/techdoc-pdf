"""Run with python gui.py after installing the project."""
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path
import shutil
from techdoc_pdf import main as process_cli
import sys
import threading
import queue

def main():
    root = tk.Tk()
    root.title("TechDoc PDF")
    source, output, language = tk.StringVar(), tk.StringVar(), tk.StringVar(value="eng+chi_sim")
    ocr, compress, blank = tk.BooleanVar(), tk.BooleanVar(value=True), tk.BooleanVar()
    status = tk.StringVar(value="就绪")
    def choose_output(*args):
        if source.get():
            p = Path(source.get())
            dest = p.parent / (p.stem + "_Output")
            n = 2
            while dest.exists():
                dest = p.parent / (p.stem + "_Output" + str(n))
                n += 1
            output.set(str(dest))
    source.trace_add("write", choose_output)
    for row, (label, var) in enumerate([("源文件或文件夹", source), ("输出目录", output), ("OCR 语言", language)]):
        tk.Label(root, text=label).grid(row=row, column=0, sticky="w")
        tk.Entry(root, textvariable=var, width=48).grid(row=row, column=1)
    tk.Button(root, text="PDF", command=lambda: source.set(filedialog.askopenfilename(filetypes=[("PDF", "*.pdf")]) or source.get())).grid(row=0,column=2)
    tk.Button(root, text="文件夹", command=lambda: source.set(filedialog.askdirectory() or source.get())).grid(row=0,column=3)
    def browse_output():
        folder = filedialog.askdirectory()
        if folder:
            output.set(str(Path(folder) / "TechDoc_Output"))
    tk.Button(root,text="选择目录",command=browse_output).grid(row=1,column=2)
    for row, (label,var) in enumerate([("OCR 文字识别",ocr),("PDF 压缩",compress),("删除结构性空白页",blank)],3):
        tk.Checkbutton(root,text=label,variable=var).grid(row=row,column=1,sticky="w")
    results = queue.Queue()
    def poll():
        try:
            code, log = results.get_nowait()
        except queue.Empty:
            root.after(200,poll)
            return
        button.config(state="normal")
        status.set("处理完成" if code == 0 else "处理失败")
        if code != 0:
            messagebox.showerror("处理失败",log[-3000:])
    def start():
        if not source.get() or not output.get() or Path(output.get()).exists():
            messagebox.showerror("Input","Choose a source and a new output directory.")
            return
        if ocr.get() and not shutil.which("ocrmypdf"):
            messagebox.showerror("OCR 不可用","本版本尚未集成 OCR 引擎，请取消 OCR 后测试压缩。")
            return
        cmd = [source.get(),output.get(),"--language",language.get()]
        for enabled,flag in [(ocr.get(),"--ocr"),(compress.get(),"--compress"),(blank.get(),"--remove-blank")]:
            if enabled: cmd.append(flag)
        def worker():
            try:
                process_cli(cmd)
                results.put((0,""))
            except (Exception, SystemExit) as exc:
                results.put((1,str(exc)))
        button.config(state="disabled")
        status.set("正在处理，请等待…")
        threading.Thread(target=worker,daemon=True).start()
        root.after(200,poll)
    button = tk.Button(root,text="开始处理",command=start)
    button.grid(row=6,column=1)
    tk.Label(root,textvariable=status).grid(row=7,column=1)
    root.mainloop()

if __name__ == "__main__":
    main()
