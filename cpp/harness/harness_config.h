// Configuration loader for Agent-PvZ-endless static harness.
// License: GPL-3.0 (see cpp/LICENSE).

#ifndef AGENT_PVZ_HARNESS_CONFIG_H_
#define AGENT_PVZ_HARNESS_CONFIG_H_

#include "json_mini.h"

#include <Windows.h>
#include <algorithm>
#include <climits>
#include <fstream>
#include <optional>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

namespace agent_pvz {

// Base layer type matching src/agent_pvz/parser/lineup.py BASES and
// external/pvztoolkit/inc/lineup.h base values (0=none, 1=lily_pad, 2=flower_pot, 3=grave).
enum class BaseType : int {
    None = 0,
    LilyPad = 1,
    FlowerPot = 2,
    Grave = 3,
};

struct LineupCell {
    int row = 1;            // 1-based [1..6]
    int col = 1;            // 1-based [1..9]
    BaseType base = BaseType::None;
    bool base_im = false;
    int plant = -1;         // -1 = empty, 0..47 = SeedType
    bool imitater = false;  // alias: plant_im
    bool wake = false;      // alias: plant_awake
    bool pumpkin = false;
    bool pumpkin_im = false;
    bool coffee = false;
    bool coffee_im = false;
    bool ladder = false;
    bool grave = false;
};

struct Probe {
    int wave;
    int rel_t;
    std::string label;
};

struct SamplingRules {
    bool enabled = true;
    int damage_merge_window_cs = 50; // Diagnostic aggregation policy, in cs.
    int merge_window_cs = 5; // ADR-0005, section 4
    std::vector<Probe> extra_probes;
    bool capture_incidents = false;
    std::string incidents_dir;
    int max_incidents = 5;
};

struct RunConfig {
    bool capture_avz_logger = true;
    SamplingRules sampling_rules;
    // Matches AAsm::SURVIVAL_ENDLESS_STAGE_3 (13) in external/AsmVsZombies/inc/avz_asm.h.
    int game_mode = 13;
    // 0=DE, 1=NE, 2=PE, 3=FE, 4=RE, 5=ME (AMainObject::Scene at +0x554c).
    int scene = 2;
    int target_rounds = 3;
    float game_speed = 1.0f;
    // Round-1 starting sun injected before combat (< 0 keeps the save's native sun).
    int initial_sun = 8000;
    // Clear residual save card cooldowns on Round-1 fight entry only (never Round 2+).
    bool reset_card_cds_on_start = true;
    bool unlimited_sun = false;
    bool auto_collect = true;
    bool background_running = true;
    bool reset_lineup_each_round = false;
    bool reset_cobs_each_round = false;
    // "average" (ASetZombieMode::AVERAGE) or "internal" (ASetZombieMode::INTERNAL).
    std::string zombie_mode = "average";
    std::vector<int> zombies;
    // Fail-fast on monitored core plant loss.
    bool fail_on_core_loss = true;
    // True when JSON explicitly supplies fail_fast_cells (including []).
    // When false, monitor purple card bodies (40..47) from lineup_cells.
    bool has_fail_fast_cells = false;
    std::vector<std::pair<int, int>> fail_fast_cells;
    std::string telemetry_path;
    std::string checkpoints_dir;
    int checkpoint_window = 5;
    bool resume_save_mode = false;
    std::string config_path;
    std::vector<LineupCell> lineup_cells;

    bool PreserveSave(int round_index) const {
        return resume_save_mode && round_index == 1;
    }
};

// Matches ConstEnums.h:1052-1059 SEED_GATLINGPEA (40) .. SEED_COBCANNON (47).
inline bool IsPurpleCardPlant(int plant) {
    return plant >= 40 && plant <= 47;
}

inline std::string GetEnvString(const char* name) {
    DWORD needed = GetEnvironmentVariableA(name, nullptr, 0);
    if (needed == 0)
        return "";
    std::string val(needed, '\0');
    DWORD got = GetEnvironmentVariableA(name, val.data(), needed);
    if (got == 0)
        return "";
    if (!val.empty() && val.back() == '\0')
        val.pop_back();
    else
        val.resize(got);
    return val;
}

inline std::string ResolveDefaultPath(const char* suffix) {
    std::string temp = GetEnvString("TEMP");
    if (temp.empty())
        temp = GetEnvString("TMP");
    if (temp.empty())
        temp = "C:\\Windows\\Temp";
    if (!temp.empty() && temp.back() != '\\' && temp.back() != '/')
        temp.push_back('\\');
    return temp + "agent_pvz\\" + suffix;
}

inline std::optional<BaseType> ParseBaseType(const json::Value* v) {
    if (!v || v->is_null())
        return BaseType::None;
    if (v->is_number()) {
        if (v->num_val >= 0 && v->num_val <= 3 && std::trunc(v->num_val) == v->num_val)
            return static_cast<BaseType>(v->as_int());
        return std::nullopt;
    }
    if (v->is_string()) {
        const std::string& s = v->str_val;
        if (s == "none") return BaseType::None;
        if (s == "lily_pad" || s == "lily") return BaseType::LilyPad;
        if (s == "flower_pot" || s == "pot") return BaseType::FlowerPot;
        if (s == "grave") return BaseType::Grave;
    }
    return std::nullopt;
}

inline bool LoadRunConfig(RunConfig& cfg, std::string& err_out) {
    err_out.clear();
    cfg = RunConfig{};
    std::string path = GetEnvString("AGENT_PVZ_RUN_CONFIG");
    if (path.empty())
        path = ResolveDefaultPath("run_config.json");
    cfg.config_path = path;
    cfg.telemetry_path = ResolveDefaultPath("telemetry.jsonl");

    std::ifstream ifs(path, std::ios::in | std::ios::binary);
    if (!ifs.is_open()) {
        err_out = "cannot open run config: " + path;
        return false;
    }
    std::ostringstream oss;
    oss << ifs.rdbuf();
    std::string content = oss.str();
    // Strip UTF-8 BOM if present.
    if (content.size() >= 3 &&
        static_cast<unsigned char>(content[0]) == 0xEF &&
        static_cast<unsigned char>(content[1]) == 0xBB &&
        static_cast<unsigned char>(content[2]) == 0xBF) {
        content.erase(0, 3);
    }

    json::Value root;
    if (!json::Parse(content, root, err_out)) {
        err_out = "JSON parse error in " + path + ": " + err_out;
        return false;
    }
    if (!root.is_object()) {
        err_out = "run_config.json root must be an object";
        return false;
    }

    // Keep diagnostics reachable even if a later field fails validation.
    if (auto* v = root.get("telemetry_path"); v && v->is_string() && !v->str_val.empty())
        cfg.telemetry_path = v->str_val;

    for (auto key : {"resume_save_mode", "reset_lineup_each_round", "reset_cobs_each_round",
                     "reset_card_cds_on_start", "unlimited_sun"}) {
        if (auto* v = root.get(key); v && !v->is_bool()) {
            err_out = std::string(key) + " must be a boolean";
            return false;
        }
    }
    auto read_int = [&](const json::Value& obj, const char* key, int low, int high, int& out) {
        auto* v = obj.get(key);
        if (!v)
            return true;
        if (!v->is_number() || v->num_val < low || v->num_val > high || std::trunc(v->num_val) != v->num_val) {
            err_out = std::string(key) + " must be an integer in range";
            return false;
        }
        out = static_cast<int>(v->num_val);
        return true;
    };
    if (!read_int(root, "game_mode", 0, 73, cfg.game_mode) ||
        !read_int(root, "scene", 0, 5, cfg.scene) ||
        !read_int(root, "target_rounds", 1, INT_MAX, cfg.target_rounds))
        return false;
    if (auto* v = root.get("resume_save_mode")) cfg.resume_save_mode = v->as_bool(false);
    if (auto* v = root.get("checkpoint_window")) {
        if (!v->is_number() || v->num_val < 0 || v->num_val > INT_MAX ||
            v->num_val != static_cast<int>(v->num_val)) {
            err_out = "checkpoint_window must be a non-negative integer within int range";
            return false;
        }
        cfg.checkpoint_window = static_cast<int>(v->num_val);
    }
    if (auto* v = root.get("checkpoints_dir")) {
        if (!v->is_string() || std::any_of(v->str_val.begin(), v->str_val.end(),
                [](unsigned char ch) { return ch == 0 || ch > 127; })) {
            err_out = "checkpoints_dir must be an ASCII path";
            return false;
        }
        cfg.checkpoints_dir = v->str_val;
    }
    if (auto* v = root.get("game_speed")) {
        const float speed = static_cast<float>(v->as_double());
        if (!std::isfinite(speed) || speed <= 0) {
            err_out = "game_speed must be a positive number";
            return false;
        }
        cfg.game_speed = speed;
    }
    if (auto* v = root.get("initial_sun")) {
        if (v->is_null()) {
            cfg.initial_sun = -1;
        } else if (v->is_number() && v->num_val >= static_cast<double>(INT_MIN) &&
                   v->num_val <= static_cast<double>(INT_MAX) &&
                   v->num_val == static_cast<int>(v->num_val)) {
            cfg.initial_sun = static_cast<int>(v->num_val);
        } else {
            err_out = "initial_sun must be an integer or null";
            return false;
        }
    }
    if (auto* v = root.get("reset_card_cds_on_start")) {
        cfg.reset_card_cds_on_start = v->as_bool(true);
    }
    if (auto* v = root.get("unlimited_sun")) cfg.unlimited_sun = v->as_bool(false);
    if (auto* v = root.get("auto_collect")) cfg.auto_collect = v->as_bool(true);
    if (auto* v = root.get("background_running")) cfg.background_running = v->as_bool(true);
    if (auto* v = root.get("reset_lineup_each_round")) cfg.reset_lineup_each_round = v->as_bool(false);
    if (auto* v = root.get("reset_cobs_each_round")) cfg.reset_cobs_each_round = v->as_bool(false);
    if (auto* v = root.get("fail_on_core_loss")) cfg.fail_on_core_loss = v->as_bool(true);
    if (auto* v = root.get("fail_fast_cells"); v && !v->is_null()) {
        if (!v->is_array()) {
            err_out = "fail_fast_cells must be an array of [row, col]";
            return false;
        }
        cfg.has_fail_fast_cells = true;
        cfg.fail_fast_cells.clear();
        for (const auto& item : v->arr_val) {
            if (!item.is_array() || item.arr_val.size() != 2 ||
                !item.arr_val[0].is_number() || !item.arr_val[1].is_number())
                continue;
            int r = item.arr_val[0].as_int(0);
            int c = item.arr_val[1].as_int(0);
            if (r < 1 || r > 6 || c < 1 || c > 9)
                continue;
            if (r != item.arr_val[0].num_val || c != item.arr_val[1].num_val)
                continue;
            std::pair<int, int> rc{r, c};
            if (std::find(cfg.fail_fast_cells.begin(), cfg.fail_fast_cells.end(), rc) ==
                cfg.fail_fast_cells.end()) {
                cfg.fail_fast_cells.push_back(rc);
            }
        }
    }
    if (auto* v = root.get("zombie_mode"); v && v->is_string()) cfg.zombie_mode = v->as_string("average");

    if (auto* v = root.get("capture_avz_logger")) cfg.capture_avz_logger = v->as_bool(true);
    if (auto* v = root.get("sampling_rules"); v && v->is_object()) {
        auto& rules = cfg.sampling_rules;
        if (auto* f = v->get("enabled")) rules.enabled = f->as_bool(true);
        if (auto* f = v->get("merge_window_cs")) rules.merge_window_cs = std::max(0, f->as_int(5));
        if (auto* f = v->get("damage_merge_window_cs")) {
            if (!f->is_number() || f->num_val < 0 || f->num_val > INT_MAX ||
                f->num_val != static_cast<int>(f->num_val)) {
                err_out = "damage_merge_window_cs must be a non-negative integer";
                return false;
            }
            rules.damage_merge_window_cs = static_cast<int>(f->num_val);
        }
        if (auto* f = v->get("capture_incidents")) rules.capture_incidents = f->as_bool();
        if (auto* f = v->get("incidents_dir")) rules.incidents_dir = f->as_string();
        if (auto* f = v->get("max_incidents")) rules.max_incidents = std::max(0, f->as_int(5));
        if (auto* f = v->get("extra_probes"); f && f->is_array()) {
            for (const auto& p : f->arr_val) {
                auto* wave = p.get("wave");
                auto* time = p.get("rel_t");
                auto* label = p.get("label");
                if (!wave || wave->as_int() < 1 || !time || !time->is_number() ||
                    !label || !label->is_string()) {
                    err_out = "invalid extra_probe: expected wave, rel_t and label";
                    continue;
                }
                rules.extra_probes.push_back({wave->as_int(), time->as_int(), label->str_val});
            }
        }
    }

    if (auto* v = root.get("zombies"); v && v->is_array()) {
        cfg.zombies.clear();
        for (const auto& z : v->arr_val) {
            if (z.is_number()) {
                int ztype = z.as_int(-1);
                if (ztype >= 0 && ztype <= 32)
                    cfg.zombies.push_back(ztype);
            }
        }
    }

    if (auto* v = root.get("lineup_cells")) {
        if (!v->is_array()) {
            err_out = "lineup_cells must be an array";
            return false;
        }
        cfg.lineup_cells.clear();
        cfg.lineup_cells.reserve(v->arr_val.size());
        for (const auto& item : v->arr_val) {
            LineupCell cell;
            if (!item.is_object() || !item.get("row") || !item.get("col") ||
                !read_int(item, "row", 1, 6, cell.row) || !read_int(item, "col", 1, 9, cell.col)) {
                err_out = "invalid lineup cell coordinates";
                return false;
            }
            for (auto key : {"base_im", "imitater", "plant_im", "wake", "plant_awake", "pumpkin",
                             "pumpkin_im", "coffee", "coffee_im", "ladder", "grave"}) {
                if (auto* f = item.get(key); f && !f->is_bool()) {
                    err_out = std::string("invalid lineup cell flag: ") + key;
                    return false;
                }
            }
            auto base = ParseBaseType(item.get("base"));
            if (!base) {
                err_out = "invalid lineup cell base";
                return false;
            }
            cell.base = *base;
            if (auto* f = item.get("base_im")) cell.base_im = f->as_bool(false);
            if (auto* f = item.get("plant"); f && !f->is_null() && !read_int(item, "plant", -1, 47, cell.plant))
                return false;
            if (auto* f = item.get("imitater")) cell.imitater = f->as_bool(false);
            else if (auto* f = item.get("plant_im")) cell.imitater = f->as_bool(false);

            if (auto* f = item.get("wake")) cell.wake = f->as_bool(false);
            else if (auto* f = item.get("plant_awake")) cell.wake = f->as_bool(false);

            if (auto* f = item.get("pumpkin")) cell.pumpkin = f->as_bool(false);
            if (auto* f = item.get("pumpkin_im")) cell.pumpkin_im = f->as_bool(false);
            if (auto* f = item.get("coffee")) cell.coffee = f->as_bool(false);
            if (auto* f = item.get("coffee_im")) cell.coffee_im = f->as_bool(false);
            if (auto* f = item.get("ladder")) cell.ladder = f->as_bool(false);
            if (auto* f = item.get("grave")) cell.grave = f->as_bool(false);
            if (cell.base == BaseType::Grave)
                cell.grave = true;

            if (cell.base == BaseType::None && cell.plant < 0 && !cell.pumpkin &&
                !cell.coffee && !cell.ladder && !cell.grave) {
                err_out = "empty lineup cell";
                return false;
            }
            cfg.lineup_cells.push_back(cell);
        }
    }

    return err_out.empty();
}

} // namespace agent_pvz

#endif // AGENT_PVZ_HARNESS_CONFIG_H_
