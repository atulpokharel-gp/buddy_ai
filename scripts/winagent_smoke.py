import sys
sys.path.insert(0, r'C:\Users\atulp\Desktop\localbuddy-ai')
from windows_agent import list_installed_apps, launch_app, ui_inspect, ui_action, list_running_windows
import time

print("=== list_installed_apps('notepad') ===")
apps = list_installed_apps('notepad')
print(f"matches: {len(apps)}")
for a in apps[:5]:
    print(f"  - {a['name']!r:50} exe={a.get('exe','')!r}")

print("\n=== list_installed_apps total cache size ===")
print(f"total: {len(list_installed_apps())}")

print("\n=== launch_app('notepad') ===")
r = launch_app('notepad')
print(r)
pid = r.get('pid')
time.sleep(1.0)

print("\n=== list_running_windows (filter notepad) ===")
for w in list_running_windows():
    if 'notepad' in (w.get('title') or '').lower() or w.get('pid') == pid:
        print(' ', w)

print("\n=== ui_inspect notepad depth=2 ===")
tree = ui_inspect('Notepad', depth=2)
import json
print(json.dumps(tree, indent=2)[:1500])

print("\n=== ui_action: type into notepad + close ===")
res = ui_action('Notepad', [
    {"op": "type", "value": "hello from Guide"},
    {"op": "hotkey", "value": "%{F4}"},   # Alt+F4
    {"op": "hotkey", "value": "{TAB}{ENTER}"},  # Don't save
])
print(res)
