// Cars 2 hooks (compiled for this port; renut_engine/hooks.cpp is Banjo's leftover and is not in RENUT_SOURCES).
#include "renut_engine/guest_fibers.h"

// Cars 2 uses the XDK's fiber scheduler (sub_8230Bxxx): it queues work to two fibers (contexts at scheduler+84 and +88)
// and the main thread waits in sub_8230B750 while sub_8230B850 switches to them. The XDK's SwitchToFiber only moves the
// guest stack; recompiled code keeps its call chain on the host stack, so the queued work never runs and the main
// thread loops forever before the first frame. Run the switch as host fibers (renut_engine/guest_fibers.h).
RENUT_GUEST_FIBER_SWITCH_HOOK(sub_8280D460)
