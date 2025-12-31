import flet as ft
import os
import datetime
import threading
import subprocess
import re
import atexit 
import sys
from engine import run_interpolation, run_upscale, run_hybrid_process
from hardware import get_gpu_name

# --- COLOR PALETTE ---
BG_COLOR = "#050508"         
CARD_COLOR = "#101014"       
ACCENT_PINK = "#d000ff"      
ACCENT_GREEN = "#00ff9d"     
ACCENT_PURPLE = "#6e00ff"    
ACCENT_RED = "#ff0055" 
DROPDOWN_BG = "#1e1e24" 

class LogItem(ft.Container):
    def __init__(self, message, msg_type="info"):
        super().__init__()
        now = datetime.datetime.now().strftime("%H:%M:%S")
        
        if msg_type == "success":
            color = ACCENT_GREEN
            icon = ft.Icons.CHECK_CIRCLE
        elif msg_type == "error":
            color = "red"
            icon = ft.Icons.ERROR
        elif msg_type == "progress":
            color = ACCENT_PINK
            icon = ft.Icons.BOLT
        elif msg_type == "warn":
            color = "yellow"
            icon = ft.Icons.WARNING
        else:
            color = "white"
            icon = ft.Icons.INFO_OUTLINE

        self.content = ft.Row([
            ft.Text(f"[{now}]", color="grey", size=12, font_family="Consolas"),
            ft.Icon(icon, color=color, size=16),
            ft.Text(message, color=color, size=13, weight="w500", expand=True)
        ], spacing=10)
        self.padding = ft.padding.only(left=10, right=10, top=2, bottom=2)

class main_app:
    def __init__(self, page: ft.Page):
        self.page = page
        self.setup_page()
        self.build_ui()
        self.check_environment()
        self.is_running = False
        self.selected_files = [] 
        self.last_progress = 0.0
        
        # --- SAFETY: Register exit handler ---
        atexit.register(self.kill_processes)

    def setup_page(self):
        self.page.title = "AI MEDIA STUDIO // ULTIMATE EDITION v10.3"
        self.page.theme_mode = ft.ThemeMode.DARK
        self.page.bgcolor = BG_COLOR
        self.page.padding = 30
        self.page.window_width = 1280
        self.page.window_height = 850

    def log(self, message, type="info"):
        self.log_column.controls.insert(0, LogItem(message, type))
        if len(self.log_column.controls) > 100:
            self.log_column.controls.pop()
        self.page.update()

    def update_progress_from_engine(self, line):
        clean_line = line.strip()
        
        # --- SMOOTH PROGRESS LOGIC ---
        if "%" in clean_line:
            try:
                match = re.search(r"(\d+(?:\.\d+)?)%", clean_line)
                if match:
                    percent = float(match.group(1))
                    if percent > self.last_progress:
                        self.last_progress = percent
                        self.progress_bar.value = percent / 100.0
                        self.status_text.value = f"Processing... {percent:.1f}%"
                        self.page.update()
            except: pass
            return

        if clean_line and not clean_line.startswith("frame="):
            self.log(clean_line, "info")

    def check_environment(self):
        gpu = get_gpu_name()
        self.gpu_text.value = gpu[:25]
        self.log(f"System ready. GPU Detected: {gpu}", "success")
        
        current_path = os.getcwd()
        if " " in current_path:
            self.log("CRITICAL: Spaces found in path!", "error")
            self.log("MOVE PROJECT TO: C:\\Enhancer", "warn")

    def pick_file_result(self, e: ft.FilePickerResultEvent):
        if e.files:
            self.selected_files = e.files
            count = len(self.selected_files)
            
            if count == 1:
                self.file_display_name.value = os.path.basename(self.selected_files[0].path)
            else:
                self.file_display_name.value = f"{count} files selected (Batch Mode)"
                
            self.file_display_container.visible = True
            self.browse_container.visible = False
            self.log(f"Added {count} file(s) to queue.", "info")
            self.page.update()

    def clear_file(self, e):
        self.selected_files = []
        self.file_display_container.visible = False
        self.browse_container.visible = True
        self.page.update()

    def kill_processes(self):
        """Forcefully kills all child processes."""
        try:
            if os.name == 'nt':
                flags = subprocess.CREATE_NO_WINDOW
                subprocess.run("taskkill /F /IM ffmpeg.exe /T", shell=True, capture_output=True, creationflags=flags)
                subprocess.run("taskkill /F /IM rife-ncnn-vulkan.exe /T", shell=True, capture_output=True, creationflags=flags)
                subprocess.run("taskkill /F /IM realesrgan-ncnn-vulkan.exe /T", shell=True, capture_output=True, creationflags=flags)
            else:
                pass 
        except: pass

    def stop_process(self, e):
        if self.is_running:
            self.is_running = False 
            self.log("STOP REQUESTED. Killing engines immediately...", "warn")
            self.status_text.value = "STOPPING..."
            self.status_text.color = "red"
            self.kill_processes() 
            
            self.enhance_btn.visible = True
            self.stop_btn.visible = False
            self.progress_bar.value = 0
            self.page.update()

    def run_process(self, e):
        if not self.selected_files:
            self.log("Please select files first!", "error")
            return

        mode = self.tabs.selected_index 
        
        if mode == 0: # Video Mode
            if self.vid_scale.value == "1" and self.vid_fps.value == "1":
                self.log("Error: Both Upscale and Smoothness are OFF.", "error")
                self.log("Please select at least one enhancement.", "warn")
                return
        
        self.is_running = True
        self.enhance_btn.visible = False
        self.stop_btn.visible = True
        self.progress_bar.visible = True
        self.progress_bar.value = 0 
        self.last_progress = 0.0 
        self.page.update()

        def thread_target():
            total_files = len(self.selected_files)
            
            for index, file_obj in enumerate(self.selected_files):
                if not self.is_running:
                    break

                inp = file_obj.path
                base_name = os.path.splitext(inp)[0]
                filename = os.path.basename(inp)
                
                current_step = index + 1
                self.status_text.value = f"[{current_step}/{total_files}] Starting: {filename}"
                self.status_text.color = ACCENT_PINK
                self.progress_bar.value = 0
                self.last_progress = 0.0 
                self.page.update()
                
                try:
                    cb = self.update_progress_from_engine

                    if mode == 1: # IMAGE MODE
                        scale = self.img_scale.value
                        model = self.img_model.value
                        out = f"{base_name}_Enhance_{scale}x.png"
                        
                        # Note: engine.py v10.2 handles the "16" logic internally
                        self.log(f"[{current_step}/{total_files}] Processing Image ({scale}x)...", "info")
                        run_upscale(inp, out, scale, model, is_video=False, callback=cb)
                    
                    else: # VIDEO MODE
                        fps_boost = self.vid_fps.value
                        scale = self.vid_scale.value
                        model = self.vid_model.value
                        
                        if fps_boost != "1" and scale != "1":
                            out = f"{base_name}_HYBRID.mp4"
                            self.log(f"[{current_step}/{total_files}] Hybrid Mode...", "info")
                            run_hybrid_process(inp, out, fps_boost, scale, model, callback=cb)
                        elif fps_boost != "1":
                            out = f"{base_name}_FPS_{fps_boost}x.mp4"
                            self.log(f"[{current_step}/{total_files}] Smoothness Mode...", "info")
                            run_interpolation(inp, out, fps_boost, callback=cb)
                        else: 
                            out = f"{base_name}_Upscale_{scale}x.mp4"
                            self.log(f"[{current_step}/{total_files}] Upscale Mode...", "info")
                            run_upscale(inp, out, scale, model, is_video=True, callback=cb)

                    self.log(f"Finished: {os.path.basename(out)}", "success")

                except Exception as ex:
                    if self.is_running: 
                        self.log(f"Failed {filename}: {str(ex)}", "error")
            
            if self.is_running:
                self.status_text.value = "BATCH COMPLETED"
                self.status_text.color = ACCENT_GREEN
                self.progress_bar.value = 1.0
                self.progress_bar.color = ACCENT_GREEN
                self.log("Job Done.", "success")
            else:
                self.status_text.value = "ABORTED"
                self.log("Process aborted by user.", "warn")
            
            self.is_running = False
            self.enhance_btn.visible = True
            self.stop_btn.visible = False
            self.page.update()

        threading.Thread(target=thread_target, daemon=True).start()

    def build_ui(self):
        self.file_picker = ft.FilePicker(on_result=self.pick_file_result)
        self.page.overlay.append(self.file_picker)

        self.gpu_text = ft.Text("Detecting...", size=12, weight="bold", color=ACCENT_GREEN)
        
        # --- DROPDOWNS ---
        self.vid_model = ft.Dropdown(
            label="AI Model", 
            options=[ft.dropdown.Option("realesr-animevideov3", "Fast Video"), ft.dropdown.Option("realesrgan-x4plus", "High Detail")], 
            value="realesr-animevideov3", expand=True, text_size=12, 
            bgcolor=DROPDOWN_BG, filled=True, border_color="#333", focused_bgcolor=DROPDOWN_BG
        )
        
        self.vid_scale = ft.Dropdown(
            label="Resolution Increase", 
            options=[
                ft.dropdown.Option("1", "Off (No Upscale)"), 
                ft.dropdown.Option("2", "2x (HD -> 4K)"), 
                ft.dropdown.Option("4", "4K (FHD -> 8K)")
            ], 
            value="1", width=140, text_size=12, 
            bgcolor=DROPDOWN_BG, filled=True, border_color="#333", focused_bgcolor=DROPDOWN_BG
        )
        
        self.vid_fps = ft.Dropdown(
            label="Smoothness", 
            options=[
                ft.dropdown.Option("1", "Off (Standard FPS)"), 
                ft.dropdown.Option("2", "Double (60 FPS)"), 
                ft.dropdown.Option("4", "Quad (120 FPS)")
            ], 
            value="1", expand=True, text_size=12, 
            bgcolor=DROPDOWN_BG, filled=True, border_color="#333", focused_bgcolor=DROPDOWN_BG
        )
        
        self.img_model = ft.Dropdown(
            label="AI Model", 
            options=[
                ft.dropdown.Option("realesrgan-x4plus", "Photo Realism (Slow)"), 
                ft.dropdown.Option("realesrgan-x4plus-anime", "Anime/Art (Medium)"),
                ft.dropdown.Option("realesr-animevideov3", "Turbo (Fastest)")
            ], 
            value="realesrgan-x4plus", expand=True, text_size=12, 
            bgcolor=DROPDOWN_BG, filled=True, border_color="#333", focused_bgcolor=DROPDOWN_BG
        )
        
        self.img_scale = ft.Dropdown(
            label="Scale", 
            options=[
                ft.dropdown.Option("2", "2x"), 
                ft.dropdown.Option("4", "4x"), 
                ft.dropdown.Option("8", "8x"), 
                ft.dropdown.Option("16", "16x (Ultra)")
            ], 
            value="4", width=120, text_size=12, 
            bgcolor=DROPDOWN_BG, filled=True, border_color="#333", focused_bgcolor=DROPDOWN_BG
        )

        # --- HEADER ---
        header = ft.Row([
            ft.Icon(ft.Icons.AUTO_AWESOME, color=ACCENT_PINK, size=30),
            ft.Column([
                ft.Text("AI MEDIA STUDIO", size=24, weight="bold", font_family="Verdana"),
                ft.Text("ULTIMATE EDITION v10.3", size=10, color="grey", weight="bold")
            ], spacing=2),
            ft.Container(expand=True),
            ft.Container(
                content=ft.Row([
                    ft.Column([
                        ft.Text("GPU Device", size=10, color="grey"),
                        self.gpu_text
                    ], spacing=2),
                    ft.Container(width=10, height=10, bgcolor=ACCENT_GREEN, border_radius=5, margin=ft.margin.only(left=10))
                ]),
                bgcolor=CARD_COLOR, padding=15, border_radius=10, border=ft.border.all(1, "#333")
            )
        ])

        # --- SOURCE BOX ---
        self.browse_container = ft.Container(
            content=ft.Row([ft.Icon(ft.Icons.FOLDER_OPEN, color="white"), ft.Text("BROWSE FILES (BATCH)", weight="bold")], alignment=ft.MainAxisAlignment.CENTER),
            bgcolor="#222", padding=20, border_radius=8,
            on_click=lambda _: self.file_picker.pick_files(allow_multiple=True),
            border=ft.border.all(1, "#444"),
            animate=ft.Animation(100, ft.AnimationCurve.EASE_OUT)
        )

        self.file_display_name = ft.Text("", expand=True, size=12)
        self.file_display_container = ft.Container(
            content=ft.Row([
                ft.Icon(ft.Icons.INSERT_DRIVE_FILE, color=ACCENT_PINK, size=20),
                self.file_display_name,
                ft.IconButton(ft.Icons.CLOSE, icon_color="red", icon_size=18, on_click=self.clear_file)
            ]),
            bgcolor="#1a1a20", padding=10, border_radius=8, border=ft.border.all(1, ACCENT_PINK),
            visible=False
        )

        source_card = ft.Container(
            content=ft.Column([
                ft.Row([ft.Icon(ft.Icons.FOLDER, color="orange", size=16), ft.Text("SOURCE FILES", size=12, weight="bold", color="grey")]),
                ft.Divider(color="transparent", height=5),
                self.browse_container,
                self.file_display_container
            ]),
            bgcolor=CARD_COLOR, padding=20, border_radius=15
        )

        # --- TABS ---
        video_controls = ft.Column([
            ft.Text("SUPER RESOLUTION (CLARITY)", size=10, weight="bold", color=ACCENT_PURPLE),
            ft.Row([self.vid_model, self.vid_scale]),
            ft.Divider(color="transparent", height=10),
            ft.Text("FRAME INTERPOLATION (SMOOTHNESS)", size=10, weight="bold", color=ACCENT_PURPLE),
            self.vid_fps
        ])

        image_controls = ft.Column([
             ft.Text("SUPER RESOLUTION", size=10, weight="bold", color=ACCENT_PURPLE),
             ft.Row([self.img_model, self.img_scale]),
        ])

        self.tabs = ft.Tabs(
            selected_index=0,
            animation_duration=300,
            tabs=[
                ft.Tab(text="VIDEO", icon=ft.Icons.VIDEOCAM_OUTLINED, content=ft.Container(content=video_controls, padding=10)),
                ft.Tab(text="IMAGE", icon=ft.Icons.IMAGE_OUTLINED, content=ft.Container(content=image_controls, padding=10)),
            ],
            expand=True, divider_color="transparent", indicator_color=ACCENT_PINK, label_color="white", unselected_label_color="grey"
        )

        settings_card = ft.Container(content=self.tabs, bgcolor=CARD_COLOR, padding=20, border_radius=15, expand=True)

        # --- BUTTONS ---
        self.enhance_btn = ft.Container(
            content=ft.Row([ft.Icon(ft.Icons.AUTO_FIX_HIGH, color="white"), ft.Text("ENHANCE BATCH", weight="bold", size=14)], alignment=ft.MainAxisAlignment.CENTER),
            gradient=ft.LinearGradient(colors=[ACCENT_PINK, ACCENT_PURPLE]),
            padding=15, border_radius=10, on_click=self.run_process,
            shadow=ft.BoxShadow(blur_radius=15, color=ft.Colors.with_opacity(0.4, ACCENT_PINK)),
            visible=True
        )

        self.stop_btn = ft.Container(
            content=ft.Row([ft.Icon(ft.Icons.STOP_CIRCLE, color="white"), ft.Text("ABORT BATCH", weight="bold", size=14)], alignment=ft.MainAxisAlignment.CENTER),
            gradient=ft.LinearGradient(colors=[ACCENT_RED, "#880000"]),
            padding=15, border_radius=10, on_click=self.stop_process,
            shadow=ft.BoxShadow(blur_radius=15, color=ft.Colors.with_opacity(0.4, ACCENT_RED)),
            visible=False 
        )

        left_column = ft.Column([source_card, settings_card, self.enhance_btn, self.stop_btn], spacing=20, expand=4)

        # --- LOGS ---
        self.status_text = ft.Text("IDLE", color="grey", weight="bold")
        self.log_column = ft.Column(scroll=ft.ScrollMode.AUTO, expand=True, spacing=2)
        
        self.progress_bar = ft.ProgressBar(width=None, color=ACCENT_PINK, bgcolor="#222", value=0, visible=False)

        log_card = ft.Container(
            content=ft.Column([
                ft.Row([ft.Icon(ft.Icons.TERMINAL, color="grey", size=16), ft.Text("SYSTEM LOG", size=12, weight="bold", color="grey"), ft.Container(expand=True), self.status_text]),
                self.progress_bar,
                ft.Divider(color="#333"),
                ft.Container(content=self.log_column, expand=True)
            ]),
            bgcolor=CARD_COLOR, padding=20, border_radius=15, expand=True
        )

        right_column = ft.Column([log_card], expand=6)

        layout = ft.Column([
            header,
            ft.Divider(color="transparent", height=10),
            ft.Row([left_column, right_column], expand=True, spacing=30)
        ], expand=True)

        self.page.add(layout)

def main(page: ft.Page):
    app = main_app(page)
    def window_event(e):
        if e.data == "close":
            app.kill_processes()
            page.window_destroy()
            os._exit(0) 

    page.window_prevent_close = True
    page.on_window_event = window_event

ft.app(target=main)