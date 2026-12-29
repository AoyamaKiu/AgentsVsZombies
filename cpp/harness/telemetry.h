// SPDX-License-Identifier: GPL-3.0-only
#pragma once

#include "harness_config.h"

struct AMainObject;

namespace agent_pvz {
void WriteTelemetryLine(const std::string& line, bool truncate = false);

namespace telemetry {
struct CoreLossInfo {
    bool triggered = false;
    int wave = 0;
    int clock = 0;
    int row = 0;
    int col = 0;
    int plant_type = -1;
    std::string cause;
    bool has_attacker = false;
    int attacker_type = 0;
    int attacker_wave = 0;
    float attacker_x = 0.0f;
};

void Start(AMainObject& board, const RunConfig& cfg, int round);
void Before(AMainObject& board);
void After(AMainObject& board);
void Loss(AMainObject* board);
void End(bool loss);
void Log(int round, bool error, const std::string& message);

bool CoreLossTriggered();
const CoreLossInfo& LastCoreLoss();
void WriteLossDetailJson(std::ostringstream& oss, const CoreLossInfo& info);

void Capture(const SamplingRules& rules, int round, int wave, int clock);
void FinishCaptures(bool wait);
} // namespace telemetry
} // namespace agent_pvz
