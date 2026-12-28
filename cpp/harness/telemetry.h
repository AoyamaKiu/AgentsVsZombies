// SPDX-License-Identifier: GPL-3.0-only
#pragma once

#include "harness_config.h"

struct AMainObject;

namespace agent_pvz {
void WriteTelemetryLine(const std::string& line, bool truncate = false);

namespace telemetry {
void Start(AMainObject& board, const RunConfig& cfg, int round);
void Before(AMainObject& board);
void After(AMainObject& board);
void Loss(AMainObject* board);
void End(bool loss);
void Log(int round, bool error, const std::string& message);

void Capture(const SamplingRules& rules, int round, int wave, int clock);
void FinishCaptures(bool wait);
} // namespace telemetry
} // namespace agent_pvz
