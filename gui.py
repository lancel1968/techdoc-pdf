"""Run with python gui.py after installing the project."""
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path
import subprocess
import sys
import threading
import queue

def main():
    root = tk.Tk()
    root.title("TechDoc PDF")
    source, output, language = tk.StringVar(), tk.StringVar(), tk.StringVar(value="eng+chi_sim")
    ocr, compress, blank = tk.BooleanVar(), tk.BooleanVar(value=True), tk.BooleanVar()
    status = tk.StringVar(value="Ready")
    for row, (label, var) in enumerate([("Source PDF or folder", source), ("New output directory", output), ("OCR languages", language)]):
        tk.Label(root, text=label).grid(row=row, column=0, sticky="w")
        tk.Entry(root, textvariable=var, width=48).grid(row=row, column=1)
    tk.Button(root, text="PDF", command=lambda: source.set(filedialog.askopenfilename(filetypes=[("PDF", "*.pdf")]) or source.get())).grid(row=0,column=2)
    tk.Button(root, text="Folder", command=lambda: source.set(filedialog.askdirectory() or source.get())).grid(row=0,column=3)
    for row, (label,var) in enumerate([("OCR",ocr),("Compress",compress),("Remove structurally empty pages",blank)],3):
        tk.Checkbutton(root,text=label,variable=var).grid(row=row,column=1,sticky="w")
    results = queue.Queue()
    def poll():
        try:
            code, log = results.get_nowait()
        except queue.Empty:
            root.after(200,poll)
            return
        button.config(state="normal")
        status.set("Completed" if code == 0 else "Failed")
        if code != 0:
            messagebox.showerror("Processing failed",log[-3000:])
    def start():
        if not source.get() or not output.get() or Path(output.get()).exists():
            messagebox.showerror("Input","Choose a source and a new output directory.")
            return
        cmd = [sys.executable] + (["--worker"] if getattr(sys, "frozen", False) else ["-m", "techdoc_pdf"]) + [source.get(),output.get(),"--language",language.get()]
        for enabled,flag in [(ocr.get(),"--ocr"),(compress.get(),"--compress"),(blank.get(),"--remove-blank")]:
            if enabled: cmd.append(flag)
        def worker():
            try:
                result = subprocess.run(cmd,capture_output=True,text=True,errors="replace")
                results.put((result.returncode,result.stderr))
            except Exception as exc:
                results.put((1,str(exc)))
        button.config(state="disabled")
        status.set("Processing...")
        threading.Thread(target=worker,daemon=True).start()
        root.after(200,poll)
    button = tk.Button(root,text="Process",command=start)
    button.grid(row=6,column=1)
    tk.Label(root,textvariable=status).grid(row=7,column=1)
    root.mainloop()

if __name__ == "__main__":
    main()
