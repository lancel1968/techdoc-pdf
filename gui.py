"""Run with python gui.py after installing the project."""
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path
import shutil
from techdoc_pdf import main as process_cli
import sys
import threading
import queue
import webbrowser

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
        index_button.config(state="normal")
        status.set("处理完成" if code == 0 else "处理完成 · QC未通过" if code == 2 else "处理失败")
        if code == 2:
            messagebox.showwarning("QC 未通过","文件已保留，请查看 QC 报告及原始图纸。")
            if log: webbrowser.open(Path(log).resolve().as_uri())
        elif code != 0:
            messagebox.showerror("处理失败",log[-3000:])
        elif log:
            webbrowser.open(Path(log).resolve().as_uri())
    def start():
        if not source.get() or not output.get() or Path(output.get()).exists():
            messagebox.showerror("Input","Choose a source and a new output directory.")
            return
        if ocr.get() and not shutil.which("tesseract"):
            messagebox.showerror("OCR 不可用","请安装 Tesseract，并将它添加到 PATH。")
            return
        cmd = [source.get(),output.get(),"--language",language.get()]
        for enabled,flag in [(ocr.get(),"--ocr"),(compress.get(),"--compress"),(blank.get(),"--remove-blank")]:
            if enabled: cmd.append(flag)
        def worker():
            try:
                process_cli(cmd)
                results.put((0,""))
            except SystemExit as exc:
                if exc.code == 2:
                    path=Path(cmd[1])/"search.html"
                    results.put((2,str(path) if path.is_file() else ""))
                else:results.put((1,str(exc)))
            except Exception as exc:
                results.put((1,str(exc)))
        button.config(state="disabled")
        index_button.config(state="disabled")
        status.set("正在处理，请等待…")
        threading.Thread(target=worker,daemon=True).start()
        root.after(200,poll)
    vision_model, semantic_model = tk.StringVar(), tk.StringVar()
    tk.Label(root,text="本地视觉模型（可选）").grid(row=6,column=0,sticky="w")
    tk.Entry(root,textvariable=vision_model,width=48).grid(row=6,column=1)
    tk.Label(root,text="本地语义模型目录（可选）").grid(row=7,column=0,sticky="w")
    tk.Entry(root,textvariable=semantic_model,width=48).grid(row=7,column=1)
    tk.Button(root,text="选择",command=lambda:semantic_model.set(filedialog.askdirectory() or semantic_model.get())).grid(row=7,column=2)
    def start_index():
        src,dst,lang=source.get(),output.get(),language.get()
        if not src or not dst or not Path(src).is_file() or Path(dst).exists():
            messagebox.showerror("输入","请选择单本 PDF 及新的输出目录。")
            return
        vis,sem=vision_model.get().strip(),semantic_model.get().strip()
        def worker():
            try:
                from techdoc_index import build
                result=build(Path(src),Path(dst),language=lang,with_evidence=True,vision_model=vis or None,semantic_model=sem or None)
                results.put((0 if result["qc_gate_passed"] else 2,str(Path(dst)/"search.html")))
            except Exception as exc:
                results.put((1,str(exc)))
        button.config(state="disabled")
        index_button.config(state="disabled")
        status.set("正在分类及 OCR，完成后打开搜索页面…")
        threading.Thread(target=worker,daemon=True).start()
        root.after(200,poll)
    button = tk.Button(root,text="常规处理",command=start)
    button.grid(row=8,column=1,sticky="w")
    index_button = tk.Button(root,text="分类 + OCR 检索",command=start_index)
    index_button.grid(row=8,column=2,columnspan=2,sticky="w")
    tk.Label(root,textvariable=status).grid(row=9,column=1)
    root.mainloop()

if __name__ == "__main__":
    main()

