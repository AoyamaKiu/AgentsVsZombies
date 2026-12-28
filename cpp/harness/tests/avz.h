// SPDX-License-Identifier: GPL-3.0-only
// Test-only include path. Use real AvZ accessors, never a game address.
#pragma once
#include "avz_pvz_struct.h"

inline int ANowTime(int) { return 0; }
inline int AGetCobRecoverTime(APlant*) { return 0; }

inline APvzBase* TestBase() { return nullptr; }
#define AGetPvzBase TestBase
