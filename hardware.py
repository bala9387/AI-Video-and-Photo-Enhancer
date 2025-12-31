import subprocess
import os

def get_gpu_name():
    # Method 1: PowerShell (Best for modern Windows)
    try:
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        
        cmd = "powershell \"Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name\""
        result = subprocess.run(cmd, capture_output=True, text=True, startupinfo=startupinfo)
        
        if result.returncode == 0 and result.stdout.strip():
            # Split by lines and take the first real GPU
            lines = result.stdout.strip().split('\n')
            for line in lines:
                if "Intel" in line or "NVIDIA" in line or "AMD" in line:
                    return line.strip()
            return lines[0].strip() # Return whatever we found
    except:
        pass

    # Method 2: WMIC (Fallback for older/restricted systems)
    try:
        result = subprocess.run("wmic path win32_VideoController get name", capture_output=True, text=True, shell=True)
        if result.returncode == 0:
            lines = result.stdout.strip().split('\n')
            if len(lines) > 1:
                return lines[1].strip()
    except:
        pass
        
    return "Standard Graphics (Detection Failed)"