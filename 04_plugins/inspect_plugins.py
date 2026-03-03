"""
04_plugins/inspect_plugins.py
==============================
Query the GStreamer plugin registry from Python.

Useful for:
  - Checking which plugins / elements are installed
  - Understanding pad caps and properties before writing pipeline strings
  - Debugging "Could not create element 'X'" errors

This replaces running `gst-inspect-1.0` from the shell.
"""

import gi
gi.require_version("Gst", "1.0")
from gi.repository import Gst
import sys

Gst.init(None)

registry = Gst.Registry.get()


# ── 1. List all plugins ───────────────────────────────────────────────────────

def list_plugins(filter_str: str = ""):
    """Print all installed GStreamer plugins, optionally filtering by name."""
    plugins = registry.get_plugin_list()
    plugins.sort(key=lambda p: p.get_name())
    print(f"\n{'Plugin':<30}  {'Version':<10}  Description")
    print("-" * 80)
    for p in plugins:
        name = p.get_name()
        if filter_str and filter_str.lower() not in name.lower():
            continue
        print(f"  {name:<28}  {p.get_version():<10}  {p.get_description()}")
    print()


# ── 2. List all elements in a plugin ─────────────────────────────────────────

def list_elements_in_plugin(plugin_name: str):
    """Print all element factories provided by a plugin."""
    plugin = registry.find_plugin(plugin_name)
    if not plugin:
        print(f"Plugin '{plugin_name}' not found.")
        return
    features = registry.get_feature_list_by_plugin(plugin_name)
    print(f"\nElements in '{plugin_name}':")
    for f in features:
        if isinstance(f, Gst.ElementFactory):
            print(f"  {f.get_name():<30}  {f.get_longname()}")
    print()


# ── 3. Inspect a single element ───────────────────────────────────────────────

def inspect_element(element_name: str):
    """Print properties and pad templates of an element factory."""
    factory = Gst.ElementFactory.find(element_name)
    if not factory:
        print(f"Element '{element_name}' not found.")
        return

    print(f"\n{'='*60}")
    print(f"Element: {element_name}")
    print(f"  Long name : {factory.get_longname()}")
    print(f"  Class     : {factory.get_klass()}")
    print(f"  Rank      : {factory.get_rank()}")

    # --- Pad templates ---
    print(f"\n  Pad templates:")
    for tpl in factory.get_static_pad_templates():
        direction = "src" if tpl.direction == Gst.PadDirection.SRC else "sink"
        presence  = {
            Gst.PadPresence.ALWAYS   : "ALWAYS",
            Gst.PadPresence.SOMETIMES: "SOMETIMES",
            Gst.PadPresence.REQUEST  : "REQUEST",
        }.get(tpl.presence, "?")
        caps = tpl.get_caps()
        print(f"    [{direction}]  presence={presence}")
        for i in range(caps.get_size()):
            s = caps.get_structure(i)
            print(f"      {s.to_string()}")

    # --- Properties ---
    el = factory.create(element_name + "_tmp")
    if el:
        props = [p for p in el.list_properties()]
        print(f"\n  Properties ({len(props)}):")
        for p in sorted(props, key=lambda x: x.name):
            flags = ""
            if p.flags & 1:  flags += "r"
            if p.flags & 2:  flags += "w"
            val = el.get_property(p.name) if "r" in flags else "<unreadable>"
            print(f"    {p.name:<35}  [{flags}]  default={val!r}")
        el.set_state(Gst.State.NULL)

    print()


# ── 4. Find elements that match a capability ──────────────────────────────────

def find_elements_for_caps(caps_str: str):
    """Find elements that can sink or source a given caps string."""
    caps = Gst.Caps.from_string(caps_str)
    if not caps:
        print(f"Invalid caps string: {caps_str}")
        return

    factories = Gst.ElementFactory.list_get_elements(
        Gst.ELEMENT_FACTORY_TYPE_ANY, Gst.Rank.MARGINAL
    )

    print(f"\nElements compatible with caps: {caps_str}")
    print("-" * 60)
    for f in factories:
        for tpl in f.get_static_pad_templates():
            tpl_caps = tpl.get_caps()
            if tpl_caps and tpl_caps.can_intersect(caps):
                direction = "src" if tpl.direction == Gst.PadDirection.SRC else "sink"
                print(f"  {f.get_name():<30}  [{direction}]")
    print()


# ── Main ─────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage:")
        print("  python inspect_plugins.py plugins [filter]")
        print("  python inspect_plugins.py plugin  <plugin-name>")
        print("  python inspect_plugins.py element <element-name>")
        print("  python inspect_plugins.py caps    <caps-string>")
        print()
        print("Examples:")
        print("  python inspect_plugins.py plugins nvidia")
        print("  python inspect_plugins.py plugin  nvdsgst")
        print("  python inspect_plugins.py element appsink")
        print("  python inspect_plugins.py caps    'video/x-raw,format=BGR'")
        sys.exit(0)

    cmd = sys.argv[1].lower()

    if cmd == "plugins":
        list_plugins(sys.argv[2] if len(sys.argv) > 2 else "")

    elif cmd == "plugin":
        if len(sys.argv) < 3:
            print("Provide a plugin name.")
            sys.exit(1)
        list_elements_in_plugin(sys.argv[2])

    elif cmd == "element":
        if len(sys.argv) < 3:
            print("Provide an element name.")
            sys.exit(1)
        inspect_element(sys.argv[2])

    elif cmd == "caps":
        if len(sys.argv) < 3:
            print("Provide a caps string.")
            sys.exit(1)
        find_elements_for_caps(" ".join(sys.argv[2:]))

    else:
        print(f"Unknown command: {cmd}")
        sys.exit(1)
