"""Visual styling only; keeps native Tk/ttk controls and keyboard behavior."""
from tkinter import ttk


def style_glass_scrollbars(root, style, surface):
    """Translucent rounded thumbs; retain ttk scrolling and drag behavior."""
    from PIL import Image, ImageDraw, ImageTk

    # Tk must keep references to these images for the lifetime of the theme.
    root._scrollbar_images = []
    for orientation in ("Vertical", "Horizontal"):
        vertical = orientation == "Vertical"
        images = []
        for opacity in (90, 145, 205):
            image = Image.new("RGBA", (14, 28) if vertical else (28, 14))
            ImageDraw.Draw(image).rounded_rectangle(
                (3, 2, 10, 25) if vertical else (2, 3, 25, 10),
                radius=4, fill=(100, 125, 160, opacity),
            )
            photo = ImageTk.PhotoImage(image, master=root)
            root._scrollbar_images.append(photo)
            images.append(photo)
        element = f"Glass.{orientation}.Scrollbar.thumb"
        style.element_create(element, "image", images[0],
                             ("pressed", images[2]), ("active", images[1]),
                             border=(5, 6) if vertical else (6, 5), sticky="nswe")
        name = f"{orientation}.TScrollbar"
        style.layout(name, [(f"{orientation}.Scrollbar.trough", {
            "sticky": "nswe", "children": [(element, {"expand": "1", "sticky": "nswe"})],
        })])
        style.configure(name, background=surface, troughcolor=surface,
                        bordercolor=surface, lightcolor=surface, darkcolor=surface,
                        borderwidth=0, relief="flat", width=14)

COLORS = {
    "background": "#F3F6FB", "surface": "#FFFFFF", "text": "#172B4D",
    "muted": "#64748B", "border": "#DEE6F0", "accent": "#2563EB",
    "accent_hover": "#1D4ED8", "selection": "#DBEAFE", "warning": "#FFF7E6",
}


def apply_theme(root):
    c = COLORS
    root.configure(background=c["background"])
    root.option_add("*TCombobox*Listbox.background", c["surface"])
    root.option_add("*TCombobox*Listbox.foreground", c["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", c["selection"])
    root.option_add("*TCombobox*Listbox.selectForeground", c["text"])
    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", font=("Yu Gothic UI", 10), background=c["surface"], foreground=c["text"])
    style.configure("TFrame", background=c["surface"])
    style.configure("App.TFrame", background=c["background"])
    style.configure("Card.TFrame", background=c["surface"], borderwidth=1, relief="solid", bordercolor=c["border"])
    style.configure("TLabel", background=c["surface"], foreground=c["text"])
    style.configure("Muted.TLabel", foreground=c["muted"])
    style.configure("Page.TLabel", background=c["background"], foreground=c["muted"])
    style.configure("Eyebrow.TLabel", background=c["background"], foreground=c["accent"], font=("Segoe UI", 9, "bold"))
    style.configure("Title.TLabel", background=c["background"], font=("Segoe UI", 25, "bold"), foreground=c["text"])
    style.configure("Heading.TLabel", background=c["background"], font=("Yu Gothic UI", 14, "bold"))
    style.configure("Section.TLabel", font=("Yu Gothic UI", 11, "bold"))
    style.configure("Badge.TLabel", foreground=c["accent"], background="#EFF6FF", padding=(12, 6), font=("Segoe UI", 10, "bold"))
    style.configure("TButton", padding=(15, 9), borderwidth=1, relief="flat", background=c["surface"], bordercolor=c["border"], focusthickness=2, focuscolor=c["selection"])
    style.map("TButton", background=[("disabled", "#F1F5F9"), ("pressed", "#DBEAFE"), ("active", "#EFF6FF")], foreground=[("disabled", "#94A3B8")], bordercolor=[("focus", c["accent"])])
    style.configure("Accent.TButton", background=c["accent"], foreground="white", bordercolor=c["accent"], font=("Yu Gothic UI", 10, "bold"))
    style.map("Accent.TButton", background=[("disabled", "#CBD5E1"), ("pressed", "#1E40AF"), ("active", c["accent_hover"])], foreground=[("disabled", "#F8FAFC"), ("!disabled", "white")])
    style.configure("Quiet.TButton", padding=(10, 7), foreground=c["muted"])
    style.configure("Danger.TButton", foreground="#B42318")
    for widget in ("TEntry", "TCombobox", "TSpinbox"):
        style.configure(widget, padding=(10, 8), fieldbackground="#F8FAFC", bordercolor=c["border"], lightcolor=c["border"], darkcolor=c["border"], arrowsize=13)
        style.map(widget, bordercolor=[("focus", c["accent"])], fieldbackground=[("readonly", "#F8FAFC"), ("disabled", "#F1F5F9")], foreground=[("disabled", "#94A3B8"), ("readonly", c["text"])])
    style.configure("TCheckbutton", padding=(6, 6), background=c["surface"])
    style.map("TCheckbutton", background=[("active", c["surface"])])
    style.configure("TNotebook", background=c["background"], borderwidth=0, bordercolor=c["background"], lightcolor=c["background"], darkcolor=c["background"], tabmargins=(0, 0, 0, 14))
    style.configure("TNotebook.Tab", padding=(23, 12), background=c["background"], foreground=c["muted"], bordercolor=c["background"], lightcolor=c["background"], darkcolor=c["background"], borderwidth=0, font=("Yu Gothic UI", 10, "bold"))
    style.map("TNotebook.Tab", background=[("selected", c["surface"]), ("active", "#E9EFF8")], foreground=[("selected", c["accent"])])
    style.configure("Treeview", rowheight=36, background=c["surface"], fieldbackground=c["surface"], borderwidth=0, foreground=c["text"])
    style.configure("Treeview.Heading", background="#F1F5FA", foreground=c["muted"], padding=(10, 12), font=("Yu Gothic UI", 9, "bold"), relief="flat", borderwidth=0)
    style.map("Treeview", background=[("selected", c["selection"])], foreground=[("selected", "#1E40AF")])
    style.map("Treeview.Heading", background=[("active", "#E7EEF8")])
    style_glass_scrollbars(root, style, c["surface"])
    style.configure("TSeparator", background=c["border"])
    return style
