// SPDX-License-Identifier: GPL-3.0-only
#pragma once

#include "harness_config.h"
#include <deque>
#include <filesystem>

namespace agent_pvz {

struct CheckpointEntry {
    std::filesystem::path path;
};

// Keep the queue alive across round transitions. Only successful writes evict a save.
template<class Save>
std::string SaveWaveCheckpoint(const RunConfig& cfg, std::deque<CheckpointEntry>& window,
                               int round, int wave, Save save, std::error_code& ec) {
    if (cfg.checkpoints_dir.empty() || cfg.checkpoint_window <= 0)
        return {};
    const auto name = "r" + std::to_string(round) + "_w" + std::to_string(wave) + ".dat";
    const auto path = std::filesystem::path(cfg.checkpoints_dir) / name;
    std::filesystem::create_directories(path.parent_path(), ec);
    if (ec)
        return {};
    save(path.string());
    const auto bytes = std::filesystem::file_size(path, ec);
    if (ec || !bytes) {
        if (!ec) {
            std::filesystem::remove(path, ec);
            ec = std::make_error_code(std::errc::io_error);
        }
        return {};
    }
    window.push_back({path});
    while (window.size() > static_cast<size_t>(cfg.checkpoint_window)) {
        std::filesystem::remove(window.front().path, ec);
        if (ec)
            break; // Retry removal at the next wave.
        window.pop_front();
    }
    return name;
}

} // namespace agent_pvz
