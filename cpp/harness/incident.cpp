// SPDX-License-Identifier: GPL-3.0-only
#include "telemetry.h"
#include "avz.h"
#include <chrono>
#include <filesystem>
#include <future>
#include <memory>

namespace agent_pvz::telemetry {
namespace {
struct Bitmap {
    BITMAPINFO info{};
    HBITMAP handle = nullptr;
    void* bits = nullptr;
    ~Bitmap() { if (handle) DeleteObject(handle); }

    const char* Grab(HWND hwnd) {
        RECT r{};
        if (!hwnd || !GetClientRect(hwnd, &r)) return "GetClientRect";
        auto& h = info.bmiHeader;
        h.biWidth = r.right;
        h.biHeight = r.bottom; // positive height: BMP bottom-up scanlines
        if (r.right <= 0 || r.bottom <= 0 || IsIconic(hwnd)) return "invalid_client";
        const uint64_t stride = (3ULL * r.right + 3) & ~3ULL;
        const uint64_t bytes = stride * r.bottom;
        // Bound memory use in the 32-bit process, including row padding.
        if (bytes > 64ULL * 1024 * 1024) return "oversize_client";
        h.biSize = sizeof(h);
        h.biPlanes = 1;
        h.biBitCount = 24;
        h.biCompression = BI_RGB;
        h.biSizeImage = static_cast<DWORD>(bytes);
        HDC src = GetDC(hwnd);
        if (!src) return "GetDC";
        HDC dst = CreateCompatibleDC(src);
        const char* error = "CreateCompatibleDC";
        if (dst) {
            handle = CreateDIBSection(src, &info, DIB_RGB_COLORS, &bits, nullptr, 0);
            error = "CreateDIBSection";
            if (handle && bits) {
                HGDIOBJ previous = SelectObject(dst, handle);
                error = "SelectObject";
                if (previous && previous != HGDI_ERROR) {
                    error = BitBlt(dst, 0, 0, r.right, r.bottom, src, 0, 0, SRCCOPY) &&
                            GdiFlush() ? "" : "BitBlt";
                    SelectObject(dst, previous);
                }
            }
            DeleteDC(dst);
        }
        ReleaseDC(hwnd, src);
        return error;
    }

    const char* Save(const std::string& path) const {
        std::error_code ec;
        std::filesystem::create_directories(std::filesystem::path(path).parent_path(), ec);
        if (ec) return "mkdir";
        const auto& h = info.bmiHeader;
        BITMAPFILEHEADER file{};
        file.bfType = 0x4d42; // "BM"
        file.bfOffBits = sizeof(file) + sizeof(h);
        file.bfSize = file.bfOffBits + h.biSizeImage;
        std::ofstream out(path, std::ios::binary);
        if (!out) return "open";
        out.write(reinterpret_cast<const char*>(&file), sizeof(file));
        out.write(reinterpret_cast<const char*>(&h), sizeof(h));
        out.write(static_cast<const char*>(bits), h.biSizeImage);
        out.close();
        if (out) return "";
        std::filesystem::remove(path, ec);
        return "write";
    }
};

struct Job {
    std::string prefix;
    std::future<const char*> result;
};

std::vector<Job> jobs;
int attempts = 0;
int last_round = -1, last_clock = -1;

void Report(const std::string& prefix, const char* error) {
    WriteTelemetryLine(prefix + ",\"ok\":" + (*error ? "false" : "true") +
                       ",\"error\":" + json::EscapeString(error) + "}");
}
} // namespace

// Only the pixel copy uses the game thread. Serialize completion records on
// that same thread so the JSONL writer is never shared with an I/O worker.
void FinishCaptures(bool wait) {
    for (auto it = jobs.begin(); it != jobs.end();) {
        if (!wait && it->result.wait_for(std::chrono::seconds(0)) != std::future_status::ready) {
            ++it;
            continue;
        }
        const char* error = "worker";
        try { error = it->result.get(); } catch (...) {}
        Report(it->prefix, error);
        it = jobs.erase(it);
    }
}

void Capture(const SamplingRules& rules, int round, int wave, int clock) {
    if (!rules.capture_incidents || rules.incidents_dir.empty() || attempts >= rules.max_incidents ||
        (last_round == round && last_clock == clock)) return;
    last_round = round;
    last_clock = clock;
    ++attempts;
    const auto id = "r" + std::to_string(round) + "_w" + std::to_string(wave) + "_c" + std::to_string(clock);
    bool ascii = std::all_of(rules.incidents_dir.begin(), rules.incidents_dir.end(),
                             [](unsigned char ch) { return ch > 0 && ch < 128; });
    const auto path = ascii ? rules.incidents_dir + "/" + id + ".bmp" : "";
    auto* pvz = AGetPvzBase();
    auto* board = pvz ? pvz->MainObject() : nullptr;
    int now = board ? board->GameClock() : clock;
    // external/AsmVsZombies/inc/avz_pvz_struct.h: APvzBase::Hwnd, AMainObject::GameClock.
    auto bmp = std::unique_ptr<Bitmap>(new (std::nothrow) Bitmap);
    const char* error = !ascii ? "non_ascii_path" : !bmp ? "allocation" :
                        bmp->Grab(pvz ? pvz->Hwnd() : nullptr);
    std::ostringstream s;
    s << "{\"event\":\"incident_capture\",\"round_index\":" << round << ",\"wave\":" << wave
      << ",\"clock\":" << clock << ",\"incident_id\":" << json::EscapeString(id)
      << ",\"incident_clock\":" << clock << ",\"capture_clock\":" << now
      << ",\"bmp_path\":" << json::EscapeString(path)
      << ",\"width\":" << (bmp ? bmp->info.bmiHeader.biWidth : 0)
      << ",\"height\":" << (bmp ? bmp->info.bmiHeader.biHeight : 0);
    if (*error) return Report(s.str(), error);
    try {
        jobs.push_back({s.str(), std::async(std::launch::async,
            [image = std::move(bmp), path] { return image->Save(path); })});
    } catch (...) {
        Report(s.str(), "worker_start");
    }
}
} // namespace agent_pvz::telemetry
