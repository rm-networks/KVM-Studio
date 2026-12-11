"""Boot-time configuration that depends on the kind of guest system.

The new VM assistant and a later change of guest system in the VM settings both
go through here, so a VM told what it runs after the fact ends up with what a
new VM of that kind would have received.

Only the processor and clock configuration is applied: the disk bus, the network
card model and the video model stay as they are, because changing them under an
installed system stops it from starting.
"""

from __future__ import annotations

from lxml import etree

from ...profiles import Family

# Hyper-V enlightenments, the set virt-install gives a Windows guest. Windows
# then uses paravirtual services for its timers, spinlocks, TLB flushes and
# interrupts between processors instead of trapping out to QEMU on each one,
# which otherwise keeps the virtual processors busy doing nothing.
HYPERV_ON = (
    "relaxed",
    "vapic",
    "vpindex",
    "runtime",
    "synic",
    "stimer",
    "reset",
    "frequencies",
    "tlbflush",
    "ipi",
)
SPINLOCK_RETRIES = "8191"


def features_element(root: etree._Element) -> etree._Element:
    """The <features> element, created before <cpu>, <clock> or <devices> if absent."""
    features = root.find("features")
    if features is None:
        features = etree.Element("features")
        anchors = (root.find(tag) for tag in ("cpu", "clock", "devices"))
        anchor = next((a for a in anchors if a is not None), None)
        if anchor is not None:
            anchor.addprevious(features)
        else:
            root.append(features)
    return features


def clock_element(root: etree._Element) -> etree._Element:
    """The <clock> element, created before the power state elements if absent."""
    clock = root.find("clock")
    if clock is None:
        clock = etree.Element("clock")
        anchors = (
            root.find(tag) for tag in ("on_poweroff", "on_reboot", "on_crash", "pm", "devices")
        )
        anchor = next((a for a in anchors if a is not None), None)
        if anchor is not None:
            anchor.addprevious(clock)
        else:
            root.append(clock)
    return clock


def _timer(clock: etree._Element, name: str) -> etree._Element | None:
    return next((t for t in clock.findall("timer") if t.get("name") == name), None)


def _state(root: etree._Element) -> tuple[object, ...]:
    """What apply() decides, read back in an order-independent form."""
    hyperv = root.find("features/hyperv")
    enlightenments = (
        sorted((el.tag, el.get("state"), el.get("retries")) for el in hyperv)
        if hyperv is not None
        else []
    )
    clock = root.find("clock")
    offset = clock.get("offset") if clock is not None else None
    hypervclock = _timer(clock, "hypervclock") if clock is not None else None
    return (
        hyperv is not None and hyperv.get("mode"),
        tuple(enlightenments),
        offset,
        hypervclock is not None and hypervclock.get("present"),
    )


def apply(root: etree._Element, family: Family) -> bool:
    """Give the domain the processor and clock configuration of this family.

    Returns True when the XML changed, which only takes effect on the next boot.
    """
    before = _state(root)

    features = features_element(root)
    if (hyperv := features.find("hyperv")) is not None:
        features.remove(hyperv)
    if family == "windows":
        hyperv = etree.SubElement(features, "hyperv", mode="custom")
        for name in HYPERV_ON:
            etree.SubElement(hyperv, name, state="on")
        etree.SubElement(hyperv, "spinlocks", state="on", retries=SPINLOCK_RETRIES)

    clock = clock_element(root)
    # Windows reads the hardware clock as local time and writes it back on shutdown.
    clock.set("offset", "localtime" if family == "windows" else "utc")
    hypervclock = _timer(clock, "hypervclock")
    if family == "windows":
        if hypervclock is None:
            etree.SubElement(clock, "timer", name="hypervclock", present="yes")
        else:
            hypervclock.set("present", "yes")
    elif hypervclock is not None:
        clock.remove(hypervclock)

    return _state(root) != before
