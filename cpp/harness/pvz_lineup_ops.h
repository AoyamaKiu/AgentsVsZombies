// In-process PvZ 1.0.0.1051 EN lineup placement and Cob Cannon reset helpers.
// Layering order and native call addresses match external/pvztoolkit/src/pvz.cpp
// and external/pvztoolkit/src/data.cpp (GPL-3.0).
// License: GPL-3.0 (see cpp/LICENSE).

#ifndef AGENT_PVZ_LINEUP_OPS_H_
#define AGENT_PVZ_LINEUP_OPS_H_

#include "harness_config.h"

struct APlant;

namespace agent_pvz {

struct PlacementStats {
    int plants_placed = 0;
    int graves_placed = 0;
    int ladders_placed = 0;
    int cob_count = 0;
    int cobs_reset = 0;
};

// Clear grid items with matching types (1=grave, 2=crater, 3=ladder, 11=rake).
void ClearGridItems(const std::vector<int>& types);

// Delete all living, uncrushed plants on the board.
void ClearAllPlants();

// Place a plant (handles imitater immediate morph via call_put_plant_imitater).
// row0: 0..5, col0: 0..8, type: 0..47.
// Returns pointer to the resulting plant (or nullptr if invalid).
::APlant* PutPlantNative(int row0, int col0, int type, bool imitater);

// Place lineup in exact pvztoolkit SetLineup layering order:
//   clear -> lily/pot -> main plants (+ wake + potato/sunshroom grow)
//   -> pumpkin -> coffee -> grave -> ladder -> reset cobs ready.
PlacementStats ApplyLineupToBoard(const RunConfig& cfg);

// Immediately set every living Cob Cannon to STATE_COBCANNON_READY (37)
// with StateCountdown() = 0. Returns {total_live_cobs, cobs_reset}.
std::pair<int, int> ResetAllCobCannonsReady();

// Count living, uncrushed plants and Cob Cannons.
int CountLivePlants();
int CountLiveCobs();

// Call LawnApp::DoBackToMain (0x0044feb0) cleanly regardless of GameUi (2, 3, 4).
void ForceBackToMain();

// Call LawnApp::LoadingCompleted (0x00452cb0) to advance from TitleScreen (GameUi == 0)
// to Main Menu (GameUi == 1) once loading completes.
void AdvanceTitleScreen();

// Toggle PvZ 1.0.0.1051 EN background running patch (0x0054eba8: 0x2e74 <-> 0x00eb)
// so losing window focus does not auto-pause the game.
// Returns true if patch state was changed cleanly.
bool SetBackgroundRunning(bool enable);

} // namespace agent_pvz

#endif // AGENT_PVZ_LINEUP_OPS_H_
