// SPDX-License-Identifier: GPL-3.0-only
// Compile only with the real AvZ2 include directory first.
#include <avz.h>
#include <avz_auto/all.hpp>

static_assert(sizeof(void*) == 4);

void AScript() {
    using namespace avz_auto;
    auto snapshot = QueryThreats();
    (void)snapshot;
    (void)DetectZombieProfile();
    (void)NextCobRecoverTime();
    (void)CurrentField().Flight(2, 8.5f, 4);
    ACoFunctor{[] { return SmartCleanup::Run({}); }}();
    SmartCleanup::Launch({});
    SafePlant(APUFF_SHROOM, 1, 1);
    SafeRemove(1, 1, APUFF_SHROOM);
    SmartFodder fodder;
    AutoRepair repair;
    fodder.Start({});
    repair.Start({});
    fodder.Stop();
    repair.Stop();
}
