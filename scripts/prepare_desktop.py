"""Generate desktop/autostart files for review; does not install OS settings."""
import argparse
from pathlib import Path

def generate(root, output):
    root=Path(root).resolve()
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    script=root/"scripts/run_presence_gate.sh"
    quoted=str(script).replace("\\","\\\\").replace('"','\\"').replace(chr(96),"\\"+chr(96)).replace("$","\\$").replace("%","%%")
    entry=("[Desktop Entry]\nType=Application\nName=PresenceGate\n"
           f'Exec=/bin/sh "{quoted}"\n'
           "Terminal=false\nStartupNotify=false\n"
           "X-GNOME-Autostart-enabled=true\n")
    for name in ("PresenceGate.desktop","presencegate-autostart.desktop"):
        path=output/name
        if path.exists():
            raise FileExistsError(f"Refusing to overwrite: {path}")
        path.write_text(entry,encoding="utf-8")
    return output

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    folder=generate(Path(__file__).resolve().parents[1],args.output)
    print(f"Generated for review: {folder}")
    print("OS settings and ~/.config/autostart were not modified.")

if __name__=="__main__":main()
