import os
import subprocess
import shutil
import sys
import re
import uuid
import platform
import tempfile
import time

# --- CONFIGURATION ---
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

SESSION_ID = str(uuid.uuid4())[:8]
SAFE_ENV_DIR = os.path.join(tempfile.gettempdir(), "AI_STUDIO_TEMP", SESSION_ID)

def setup_environment():
    if os.path.exists(SAFE_ENV_DIR):
        try: shutil.rmtree(SAFE_ENV_DIR)
        except: pass
    os.makedirs(SAFE_ENV_DIR, exist_ok=True)
    return SAFE_ENV_DIR

def cleanup_environment():
    if os.path.exists(SAFE_ENV_DIR):
        try: shutil.rmtree(SAFE_ENV_DIR)
        except: pass

def get_gpu_vendor():
    try:
        cmd = 'wmic path win32_VideoController get name'
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=True)
        stdout, _ = process.communicate()
        output = stdout.decode().lower()
        
        if "nvidia" in output or "geforce" in output: return "nvidia"
        if "arc" in output: return "nvidia" 
        if "amd" in output or "radeon" in output: return "amd"
        if "iris" in output or "uhd" in output or "intel" in output: return "intel_integrated"
    except: pass
    
    try:
        cpu = platform.processor().lower()
        if "intel" in cpu: return "intel_integrated"
    except: pass
        
    return "intel_integrated"

def get_video_info(input_path):
    ffmpeg = os.path.join(BASE_DIR, "ffmpeg.exe")
    fps = 30.0
    width, height = 1920, 1080
    try:
        cmd = [ffmpeg, "-i", input_path]
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        stdout, _ = process.communicate()
        
        match_fps = re.search(r'(\d+(?:\.\d+)?) fps', stdout)
        if match_fps: 
            fps = float(match_fps.group(1))
        
        if fps < 1 or fps > 240: fps = 30.0
            
        match_res = re.search(r'(\d{3,5})x(\d{3,5})', stdout)
        if match_res:
            width = int(match_res.group(1))
            height = int(match_res.group(2))
    except: pass
    return fps, width, height

def count_frames(folder):
    if not os.path.exists(folder): return 0
    return len([name for name in os.listdir(folder) if name.endswith('.png')])

def run_cmd_logged(cmd, callback):
    startupinfo = None
    if os.name == 'nt':
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

    exe_path = cmd[0]
    if not os.path.exists(exe_path):
        raise FileNotFoundError(f"MISSING FILE: '{os.path.basename(exe_path)}' not found in {BASE_DIR}.")

    try:
        process = subprocess.Popen(
            cmd, 
            stdout=subprocess.PIPE, 
            stderr=subprocess.STDOUT, 
            text=True, 
            bufsize=1, 
            startupinfo=startupinfo
        )
        
        for line in iter(process.stdout.readline, ''):
            if line:
                clean = line.strip()
                if callback and clean:
                    if "%" in clean or "Error" in clean: callback(clean)
                    elif "0.00%" in clean: callback("Starting... 0%")
        
        process.stdout.close()
        return process.wait()
    except Exception as e:
        if callback: callback(f"Command Error: {e}")
        raise e

# --- ROBUST STITCHER ---
def robust_stitch(ffmpeg, fps, v_out, input_path, output_path, callback):
    startupinfo = None
    if os.name == 'nt':
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

    # 1. Try WITH Audio
    if callback: callback("Finalizing Video (Do not close)...")
    
    cmd_audio = [ffmpeg, "-framerate", str(fps), "-i", os.path.join(v_out, "%08d.png"), 
                 "-i", input_path, "-map", "0:v:0", "-map", "1:a?", 
                 "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", 
                 output_path, "-y"]
    
    try:
        subprocess.run(cmd_audio, check=True, startupinfo=startupinfo)
        return
    except Exception as e:
        if callback: callback("Audio issue detected. Retrying in Safe Mode...")

    # 2. Retry WITHOUT Audio
    cmd_silent = [ffmpeg, "-framerate", str(fps), "-i", os.path.join(v_out, "%08d.png"), 
                  "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", 
                  output_path, "-y"]
    
    try:
        subprocess.run(cmd_silent, check=True, startupinfo=startupinfo)
    except Exception as e:
        if callback: callback(f"Critical Stitch Error: {e}")
        raise e

# --- MAIN LOGIC ---

def run_interpolation(input_path, output_path, multiplier, callback=None):
    vendor = get_gpu_vendor()
    if callback: callback(f"Engine v10.2 (Auto-Detect: {vendor.upper()})")
    
    setup_environment()
    
    ffmpeg = os.path.join(BASE_DIR, "ffmpeg.exe")
    rife_exe = os.path.join(BASE_DIR, "rife-vulkan", "rife-ncnn-vulkan.exe")
    
    if not os.path.exists(rife_exe): raise Exception(f"RIFE missing in {BASE_DIR}")

    model_name = "rife-v2.3" if vendor == "intel_integrated" else "rife-v4.6"
    model_path = os.path.join(BASE_DIR, "rife-vulkan", model_name)
    if not os.path.exists(model_path): model_path = os.path.join(BASE_DIR, "rife-vulkan", "rife-v4.6")

    t_in = os.path.join(SAFE_ENV_DIR, "f_in")
    t_out = os.path.join(SAFE_ENV_DIR, "f_out")
    os.makedirs(t_in, exist_ok=True)
    os.makedirs(t_out, exist_ok=True)

    try:
        fps, w, h = get_video_info(input_path)
        target_fps = fps * int(multiplier)
        
        scale_filter = []
        if vendor == "intel_integrated" and (w > 1280 or h > 720):
            if callback: callback(f"Optimizing resolution for {vendor}...")
            scale_filter = ["-vf", "scale=-2:720"]
        else:
             scale_filter = ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
        
        if callback: callback("Step 1: Extracting frames...")
        subprocess.run([ffmpeg, "-i", input_path] + scale_filter + ["-vsync", "0", os.path.join(t_in, "%08d.png")], check=True, startupinfo=subprocess.STARTUPINFO())
        
        frame_count = count_frames(t_in)
        if frame_count == 0: raise Exception("Extraction Failed!")
        
        if frame_count < 2:
            if callback: callback("Single frame detected! Skipping interpolation...")
            shutil.copy(os.path.join(t_in, "00000001.png"), os.path.join(t_out, "00000001.png"))
            shutil.copy(os.path.join(t_in, "00000001.png"), os.path.join(t_out, "00000002.png"))
        else:
            if callback: callback(f"Step 2: AI Interpolation ({vendor.upper()})...")
            threads = "1:1" if (vendor == "intel_integrated" and str(multiplier) == "4") else ("1:1:1" if vendor == "intel_integrated" else "2:2:2")
            cmd_gpu = [rife_exe, "-i", t_in, "-o", t_out, "-m", model_path, "-n", str(multiplier), "-j", threads, "-g", "0", "-sc"]
            
            exit_code = run_cmd_logged(cmd_gpu, callback)
            
            if exit_code != 0 or count_frames(t_out) < count_frames(t_in):
                if callback: callback("GPU Error. Switching to CPU Mode...")
                if os.path.exists(t_out): shutil.rmtree(t_out)
                os.makedirs(t_out, exist_ok=True)
                cmd_cpu = [rife_exe, "-i", t_in, "-o", t_out, "-m", model_path, "-n", str(multiplier), "-g", "-1"]
                run_cmd_logged(cmd_cpu, callback)
            
        robust_stitch(ffmpeg, target_fps, t_out, input_path, output_path, callback)

    finally:
        cleanup_environment()

def run_upscale(input_path, output_path, scale, model_name, is_video=False, callback=None):
    vendor = get_gpu_vendor()
    if callback: callback(f"Engine v10.2 (Auto-Detect: {vendor.upper()})")
    
    setup_environment() 

    upscaler = os.path.join(BASE_DIR, "upscaler-vulkan", "realesrgan-ncnn-vulkan.exe")
    ffmpeg = os.path.join(BASE_DIR, "ffmpeg.exe") 
    
    if not os.path.exists(upscaler): raise Exception(f"Upscaler missing in {BASE_DIR}")

    is_turbo = "animevideov3" in model_name
    
    # --- INTELLIGENT SCALING & 16X SUPPORT ---
    actual_scale_arg = scale
    needs_resize_trick = False
    target_resize_scale = 1.0 
    
    # 1. Universal 16x Support (No native model exists, so we stack)
    if scale == "16":
        actual_scale_arg = "4"     # Run AI at 4x
        needs_resize_trick = True  
        target_resize_scale = 4.0  # Then upscale 4x -> 16x
        if callback: callback("Ultra Mode: AI 4x -> Smart Scale 16x...")

    # 2. Intel Specific Stability Overrides
    if vendor == "intel_integrated" and not is_turbo:
        if scale == "2":
            actual_scale_arg = "4"
            needs_resize_trick = True
            target_resize_scale = 0.5 
            if callback: callback("Intel Optimized: 4x -> 2x...")
        elif scale == "8":
            actual_scale_arg = "4"
            needs_resize_trick = True
            target_resize_scale = 2.0
            if callback: callback("Intel Optimized: 4x -> 8x...")

    if vendor == "intel_integrated":
        tile_size = "32"   
        threads = "1:1:1"
        use_tta = False
    else:
        tile_size = "400" if (is_turbo or scale == "2") else "200"
        threads = "2:2:2"
        use_tta = True if (not is_turbo and scale != "2") else False
        
    upscale_args = ["-s", actual_scale_arg, "-n", model_name, "-t", tile_size, "-g", "0", "-j", threads]
    if use_tta: upscale_args.append("-x")
    
    if is_video:
        v_in = os.path.join(SAFE_ENV_DIR, "v_in")
        v_out = os.path.join(SAFE_ENV_DIR, "v_out")
        os.makedirs(v_in, exist_ok=True)
        os.makedirs(v_out, exist_ok=True)
        try:
            if callback: callback("Extracting frames...")
            subprocess.run([ffmpeg, "-i", input_path, "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2", "-q:v", "1", os.path.join(v_in, "%08d.png")], check=True, startupinfo=subprocess.STARTUPINFO())
            
            if callback: callback(f"Upscaling (Tile: {tile_size})...")
            cmd = [upscaler, "-i", v_in, "-o", v_out] + upscale_args
            run_cmd_logged(cmd, callback)
            
            # Apply Resize Trick
            stitch_filter = ["scale=trunc(iw/2)*2:trunc(ih/2)*2"] 
            if needs_resize_trick:
                stitch_filter = [f"scale=trunc(iw*{target_resize_scale}/2)*2:trunc(ih*{target_resize_scale}/2)*2:flags=lanczos"] 
            
            if callback: callback("Finalizing Video (Do not close)...")
            
            cmd_stitch = [ffmpeg, "-framerate", str(get_video_info(input_path)[0]), 
                          "-i", os.path.join(v_out, "%08d.png"), 
                          "-i", input_path, "-map", "0:v:0", "-map", "1:a?", 
                          "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p", "-c:a", "aac"] + ["-vf"] + stitch_filter + [output_path, "-y"]
            
            startupinfo = None
            if os.name == 'nt':
                startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW

            try:
                subprocess.run(cmd_stitch, check=True, startupinfo=startupinfo)
            except:
                if callback: callback("Audio failed. Retrying silent...")
                cmd_silent = [ffmpeg, "-framerate", str(get_video_info(input_path)[0]), 
                              "-i", os.path.join(v_out, "%08d.png"), 
                              "-c:v", "libx264", "-crf", "17", "-pix_fmt", "yuv420p"] + ["-vf"] + stitch_filter + [output_path, "-y"]
                subprocess.run(cmd_silent, check=True, startupinfo=startupinfo)

        finally:
            cleanup_environment()
    else:
        try:
            temp_in = os.path.join(SAFE_ENV_DIR, "temp_in.png")
            temp_out = os.path.join(SAFE_ENV_DIR, "temp_out.png")
            shutil.copy(input_path, temp_in)

            if callback: callback(f"Processing Image ({scale}x)...")
            
            cmd = [upscaler, "-i", temp_in, "-o", temp_out] + upscale_args
            
            if vendor != "intel_integrated":
                 try:
                     cmd_seamless = [upscaler, "-i", temp_in, "-o", temp_out, "-s", actual_scale_arg, "-n", model_name, "-t", "0", "-g", "0"]
                     run_cmd_logged(cmd_seamless, None)
                 except:
                     run_cmd_logged(cmd, callback)
            else:
                 run_cmd_logged(cmd, callback)

            if os.path.exists(temp_out):
                if needs_resize_trick:
                    if callback: callback(f"Resizing to target {scale}x...")
                    temp_resized = os.path.join(SAFE_ENV_DIR, "temp_final.png")
                    subprocess.run([ffmpeg, "-i", temp_out, "-vf", f"scale=iw*{target_resize_scale}:-1:flags=lanczos", temp_resized, "-y"], check=True, startupinfo=subprocess.STARTUPINFO())
                    shutil.copy(temp_resized, output_path)
                else:
                    shutil.copy(temp_out, output_path)
            else:
                raise Exception("Upscale failed. No output generated.")
                
        finally:
            cleanup_environment()

def run_hybrid_process(input_path, output_path, multiplier, scale, model_name, callback=None):
    setup_environment()
    temp = os.path.join(SAFE_ENV_DIR, f"temp_hybrid_{SESSION_ID}.mp4")
    try:
        run_interpolation(input_path, temp, multiplier, callback)
        if os.path.exists(temp):
            run_upscale(temp, output_path, scale, model_name, is_video=True, callback=callback)
    finally:
        cleanup_environment()