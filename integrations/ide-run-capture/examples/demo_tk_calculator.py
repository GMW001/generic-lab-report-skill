"""Small Tk GUI for a real PyCharm + key-focus smoke test.

Window title: IDE Capture Demo
Tab focuses the first button ("3 + 5"), Space activates it; Tab again moves to
"退出", Space closes the window so PyCharm's Run process exits with code 0.
"""
import tkinter as tk


def main():
    root = tk.Tk()
    root.title("IDE Capture Demo")
    root.geometry("460x300")
    root.resizable(False, False)

    display = tk.Label(root, text="就绪：请用 Tab 聚焦按钮、Space 触发",
                       font=("Microsoft YaHei", 13), fg="#1f2937")
    display.pack(pady=24)

    def calculate():
        display.config(text="3 + 5 = 8", fg="#166534")

    def quit_app():
        root.destroy()

    calc_button = tk.Button(root, text="3 + 5", width=16, font=("Microsoft YaHei", 12),
                            command=calculate)
    calc_button.pack(pady=6)
    quit_button = tk.Button(root, text="退出", width=16, font=("Microsoft YaHei", 12),
                            command=quit_app)
    quit_button.pack(pady=6)
    root.mainloop()


if __name__ == "__main__":
    main()
