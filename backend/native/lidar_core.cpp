#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
#include <mmsystem.h>

#include "lidar_core.hpp"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#pragma comment(lib, "ws2_32.lib")
#pragma comment(lib, "winmm.lib")

#ifndef CREATE_WAITABLE_TIMER_HIGH_RESOLUTION
#define CREATE_WAITABLE_TIMER_HIGH_RESOLUTION 0x00000002
#endif

namespace {

constexpr double kPi = 3.14159265358979323846;
constexpr double kDegToRad = kPi / 180.0;
constexpr double kRadToDeg = 180.0 / kPi;
constexpr int kMaxPacketSize = 47;
constexpr uint8_t kPkgHeader = 0x54;
constexpr uint8_t kDataPkgInfo = 0x2C;
constexpr int kPointsPerPack = 12;
constexpr int kMaxTracks = 128;
constexpr int kMaxEventsPerStep = 256;
constexpr int kMaxFramePoints = 4096;
constexpr int kMaxBgBins = 3600;
constexpr int kMaxLutSize = 256 * 256;

// CRC8 lookup table verified against ldlidar_protocol.cpp
static const uint8_t kCrcTable[256] = {
    0x00, 0x4d, 0x9a, 0xd7, 0x79, 0x34, 0xe3, 0xae, 0xf2, 0xbf, 0x68, 0x25,
    0x8b, 0xc6, 0x11, 0x5c, 0xa9, 0xe4, 0x33, 0x7e, 0xd0, 0x9d, 0x4a, 0x07,
    0x5b, 0x16, 0xc1, 0x8c, 0x22, 0x6f, 0xb8, 0xf5, 0x1f, 0x52, 0x85, 0xc8,
    0x66, 0x2b, 0xfc, 0xb1, 0xed, 0xa0, 0x77, 0x3a, 0x94, 0xd9, 0x0e, 0x43,
    0xb6, 0xfb, 0x2c, 0x61, 0xcf, 0x82, 0x55, 0x18, 0x44, 0x09, 0xde, 0x93,
    0x3d, 0x70, 0xa7, 0xea, 0x3e, 0x73, 0xa4, 0xe9, 0x47, 0x0a, 0xdd, 0x90,
    0xcc, 0x81, 0x56, 0x1b, 0xb5, 0xf8, 0x2f, 0x62, 0x97, 0xda, 0x0d, 0x40,
    0xee, 0xa3, 0x74, 0x39, 0x65, 0x28, 0xff, 0xb2, 0x1c, 0x51, 0x86, 0xcb,
    0x21, 0x6c, 0xbb, 0xf6, 0x58, 0x15, 0xc2, 0x8f, 0xd3, 0x9e, 0x49, 0x04,
    0xaa, 0xe7, 0x30, 0x7d, 0x88, 0xc5, 0x12, 0x5f, 0xf1, 0xbc, 0x6b, 0x26,
    0x7a, 0x37, 0xe0, 0xad, 0x03, 0x4e, 0x99, 0xd4, 0x7c, 0x31, 0xe6, 0xab,
    0x05, 0x48, 0x9f, 0xd2, 0x8e, 0xc3, 0x14, 0x59, 0xf7, 0xba, 0x6d, 0x20,
    0xd5, 0x98, 0x4f, 0x02, 0xac, 0xe1, 0x36, 0x7b, 0x27, 0x6a, 0xbd, 0xf0,
    0x5e, 0x13, 0xc4, 0x89, 0x63, 0x2e, 0xf9, 0xb4, 0x1a, 0x57, 0x80, 0xcd,
    0x91, 0xdc, 0x0b, 0x46, 0xe8, 0xa5, 0x72, 0x3f, 0xca, 0x87, 0x50, 0x1d,
    0xb3, 0xfe, 0x29, 0x64, 0x38, 0x75, 0xa2, 0xef, 0x41, 0x0c, 0xdb, 0x96,
    0x42, 0x0f, 0xd8, 0x95, 0x3b, 0x76, 0xa1, 0xec, 0xb0, 0xfd, 0x2a, 0x67,
    0xc9, 0x84, 0x53, 0x1e, 0xeb, 0xa6, 0x71, 0x3c, 0x92, 0xdf, 0x08, 0x45,
    0x19, 0x54, 0x83, 0xce, 0x60, 0x2d, 0xfa, 0xb7, 0x5d, 0x10, 0xc7, 0x8a,
    0x24, 0x69, 0xbe, 0xf3, 0xaf, 0xe2, 0x35, 0x78, 0xd6, 0x9b, 0x4c, 0x01,
    0xf4, 0xb9, 0x6e, 0x23, 0x8d, 0xc0, 0x17, 0x5a, 0x06, 0x4b, 0x9c, 0xd1,
    0x7f, 0x32, 0xe5, 0xa8
};

inline uint8_t cal_crc8(const uint8_t* data, size_t len) {
    uint8_t crc = 0;
    for (size_t i = 0; i < len; ++i) {
        crc = kCrcTable[(crc ^ data[i]) & 0xFF];
    }
    return crc;
}

inline uint64_t qpc_now_ns() {
    static const double inv_freq_ns = []() {
        LARGE_INTEGER freq;
        QueryPerformanceFrequency(&freq);
        return 1e9 / static_cast<double>(freq.QuadPart);
    }();
    LARGE_INTEGER cnt;
    QueryPerformanceCounter(&cnt);
    return static_cast<uint64_t>(static_cast<double>(cnt.QuadPart) * inv_freq_ns);
}

inline double unix_now_sec() {
    FILETIME ft;
    GetSystemTimeAsFileTime(&ft);
    uint64_t t = (static_cast<uint64_t>(ft.dwHighDateTime) << 32) | ft.dwLowDateTime;
    // Windows epoch (1601) -> Unix epoch (1970) offset in 100ns units
    constexpr uint64_t kEpochDiff = 116444736000000000ULL;
    return static_cast<double>(t - kEpochDiff) * 1e-7;
}

inline double wrap_deg_360(double deg) {
    double r = std::fmod(deg, 360.0);
    if (r < 0.0) r += 360.0;
    return r;
}

inline double angle_diff_cw(double a_from, double a_to) {
    // Positive forward distance along increasing angle [0, 360)
    double d = wrap_deg_360(a_to - a_from);
    return d;
}

inline bool angle_in_arc_cw(double theta, double arc_start, double arc_end, double margin_deg) {
    double s = wrap_deg_360(arc_start - margin_deg);
    double e = wrap_deg_360(arc_end + margin_deg);
    double span = angle_diff_cw(s, e);
    if (span >= 359.5 || span <= 0.0) return true;
    return angle_diff_cw(s, theta) <= span;
}

// ============================================================================
// Filters: One-Euro, DEMA, and NIS-Gated Adaptive 2D Kalman
// ============================================================================

struct OneEuro1D {
    double min_cutoff = 1.6;
    double beta = 0.06;
    double d_cutoff = 1.0;
    bool initialized = false;
    double x_prev = 0.0;
    double dx_prev = 0.0;

    static double alpha_for(double cutoff, double dt) {
        double tau = 1.0 / (2.0 * kPi * std::max(0.01, cutoff));
        return 1.0 / (1.0 + tau / std::max(1e-4, dt));
    }

    void reset(double v = 0.0) {
        initialized = false;
        x_prev = v;
        dx_prev = 0.0;
    }

    double update(double x, double dt, double vel_hint = 0.0) {
        if (!initialized) {
            initialized = true;
            x_prev = x;
            dx_prev = 0.0;
            return x;
        }
        dt = std::clamp(dt, 1e-4, 0.5);
        double dx = (x - x_prev) / dt;
        double a_d = alpha_for(d_cutoff, dt);
        double edx = a_d * dx + (1.0 - a_d) * dx_prev;
        dx_prev = edx;

        double speed_mag = std::max(std::fabs(edx), std::fabs(vel_hint));
        double cutoff = min_cutoff + (beta * 150.0) * speed_mag;
        double a_x = alpha_for(cutoff, dt);
        double filtered = a_x * x + (1.0 - a_x) * x_prev;
        x_prev = filtered;
        return filtered;
    }
};

struct Dema2D {
    double alpha = 0.45;
    bool initialized = false;
    double s1x = 0.0, s1y = 0.0;
    double s2x = 0.0, s2y = 0.0;

    void reset() { initialized = false; }

    void update(double x, double y, double& out_x, double& out_y) {
        if (!initialized) {
            initialized = true;
            s1x = s2x = x;
            s1y = s2y = y;
            out_x = x;
            out_y = y;
            return;
        }
        double a = std::clamp(alpha, 0.01, 1.0);
        s1x = a * x + (1.0 - a) * s1x;
        s1y = a * y + (1.0 - a) * s1y;
        s2x = a * s1x + (1.0 - a) * s2x;
        s2y = a * s1y + (1.0 - a) * s2y;
        out_x = 2.0 * s1x - s2x;
        out_y = 2.0 * s1y - s2y;
    }
};

struct AdaptiveKalman2D {
    double x[4] = {0, 0, 0, 0};     // [x, y, vx, vy]
    double P[4][4] = {};

    void init(double px, double py, double vx = 0.0, double vy = 0.0) {
        x[0] = px; x[1] = py; x[2] = vx; x[3] = vy;
        std::memset(P, 0, sizeof(P));
        P[0][0] = 0.01;
        P[1][1] = 0.01;
        P[2][2] = 0.25;
        P[3][3] = 0.25;
    }

    void predict_step(double dt, double sigma_a, double out_x[4], double out_P[4][4]) const {
        dt = std::clamp(dt, 1e-4, 0.5);
        out_x[0] = x[0] + dt * x[2];
        out_x[1] = x[1] + dt * x[3];
        out_x[2] = x[2];
        out_x[3] = x[3];

        // F * P * F^T where F = I + dt * E_02 + dt * E_13
        double FP[4][4];
        for (int j = 0; j < 4; ++j) {
            FP[0][j] = P[0][j] + dt * P[2][j];
            FP[1][j] = P[1][j] + dt * P[3][j];
            FP[2][j] = P[2][j];
            FP[3][j] = P[3][j];
        }
        for (int i = 0; i < 4; ++i) {
            out_P[i][0] = FP[i][0] + dt * FP[i][2];
            out_P[i][1] = FP[i][1] + dt * FP[i][3];
            out_P[i][2] = FP[i][2];
            out_P[i][3] = FP[i][3];
        }

        double dt2 = dt * dt;
        double dt3 = dt2 * dt * 0.5;
        double dt4 = dt2 * dt2 * 0.25;
        double sa2 = sigma_a * sigma_a;

        out_P[0][0] += dt4 * sa2;
        out_P[1][1] += dt4 * sa2;
        out_P[0][2] += dt3 * sa2;
        out_P[2][0] += dt3 * sa2;
        out_P[1][3] += dt3 * sa2;
        out_P[3][1] += dt3 * sa2;
        out_P[2][2] += dt2 * sa2;
        out_P[3][3] += dt2 * sa2;
    }

    void update(double meas_x, double meas_y, double dt, double sigma_a_base, double sigma_a_fast,
                double sigma_m, bool nis_adaptive_q, double& out_x, double& out_y) {
        dt = std::clamp(dt, 1e-4, 0.5);
        double sigma = std::clamp(sigma_m, 1e-3, 0.10);
        double r = sigma * sigma;

        double xp[4], Pp[4][4];
        predict_step(dt, sigma_a_base, xp, Pp);

        double y0 = meas_x - xp[0];
        double y1 = meas_y - xp[1];

        double s00 = Pp[0][0] + r;
        double s01 = Pp[0][1];
        double s10 = Pp[1][0];
        double s11 = Pp[1][1] + r;
        double det = s00 * s11 - s01 * s10;
        double inv_det = (std::fabs(det) < 1e-12) ? 1e6 : (1.0 / det);
        double sinv00 = s11 * inv_det;
        double sinv01 = -s01 * inv_det;
        double sinv10 = -s10 * inv_det;
        double sinv11 = s00 * inv_det;

        if (nis_adaptive_q && sigma_a_fast > sigma_a_base) {
            double nis = y0 * (sinv00 * y0 + sinv01 * y1) + y1 * (sinv10 * y0 + sinv11 * y1);
            if (nis > 2.5) {
                double boosted_sa = std::min(sigma_a_fast, sigma_a_base * (1.0 + 1.8 * (nis - 2.5)));
                predict_step(dt, boosted_sa, xp, Pp);
                s00 = Pp[0][0] + r;
                s01 = Pp[0][1];
                s10 = Pp[1][0];
                s11 = Pp[1][1] + r;
                det = s00 * s11 - s01 * s10;
                inv_det = (std::fabs(det) < 1e-12) ? 1e6 : (1.0 / det);
                sinv00 = s11 * inv_det;
                sinv01 = -s01 * inv_det;
                sinv10 = -s10 * inv_det;
                sinv11 = s00 * inv_det;
            }
        }

        // K = Pp * H^T * S^-1 (4x2)
        double K[4][2];
        for (int i = 0; i < 4; ++i) {
            K[i][0] = Pp[i][0] * sinv00 + Pp[i][1] * sinv10;
            K[i][1] = Pp[i][0] * sinv01 + Pp[i][1] * sinv11;
        }

        for (int i = 0; i < 4; ++i) {
            x[i] = xp[i] + K[i][0] * y0 + K[i][1] * y1;
        }

        // Joseph form: P = (I - K*H)*Pp*(I - K*H)^T + K*R*K^T
        double IKH[4][4] = {{1,0,0,0},{0,1,0,0},{0,0,1,0},{0,0,0,1}};
        for (int i = 0; i < 4; ++i) {
            IKH[i][0] -= K[i][0];
            IKH[i][1] -= K[i][1];
        }
        double tmp[4][4];
        for (int i = 0; i < 4; ++i) {
            for (int j = 0; j < 4; ++j) {
                tmp[i][j] = IKH[i][0]*Pp[0][j] + IKH[i][1]*Pp[1][j] + IKH[i][2]*Pp[2][j] + IKH[i][3]*Pp[3][j];
            }
        }
        for (int i = 0; i < 4; ++i) {
            for (int j = 0; j < 4; ++j) {
                double ikht = tmp[i][0]*IKH[j][0] + tmp[i][1]*IKH[j][1] + tmp[i][2]*IKH[j][2] + tmp[i][3]*IKH[j][3];
                double krk = r * (K[i][0] * K[j][0] + K[i][1] * K[j][1]);
                P[i][j] = ikht + krk;
            }
        }

        out_x = x[0];
        out_y = x[1];
    }

    double uncertainty_mm() const {
        return std::sqrt(std::max(0.0, P[0][0] + P[1][1])) * 1000.0;
    }
};

// ============================================================================
// Warp Bilinear LUT
// ============================================================================

struct WarpLut {
    bool enabled = false;
    int32_t w = 0;
    int32_t h = 0;
    float u_min = 0.0f, u_max = 1.0f;
    float v_min = 0.0f, v_max = 1.0f;
    std::vector<float> du;
    std::vector<float> dv;

    void set(int32_t gw, int32_t gh, float u0, float u1, float v0, float v1, const float* p_du, const float* p_dv) {
        if (gw < 2 || gh < 2 || gw * gh > kMaxLutSize || !p_du || !p_dv) {
            enabled = false;
            return;
        }
        w = gw; h = gh;
        u_min = u0; u_max = u1;
        v_min = v0; v_max = v1;
        size_t n = static_cast<size_t>(gw) * static_cast<size_t>(gh);
        du.assign(p_du, p_du + n);
        dv.assign(p_dv, p_dv + n);
        enabled = true;
    }

    inline void sample(double u, double v, double& out_du, double& out_dv) const {
        if (!enabled) {
            out_du = 0.0;
            out_dv = 0.0;
            return;
        }
        double fx = (u - u_min) / std::max(1e-6f, u_max - u_min) * (w - 1);
        double fy = (v - v_min) / std::max(1e-6f, v_max - v_min) * (h - 1);
        fx = std::clamp(fx, 0.0, static_cast<double>(w - 1));
        fy = std::clamp(fy, 0.0, static_cast<double>(h - 1));

        int x0 = static_cast<int>(fx);
        int y0 = static_cast<int>(fy);
        int x1 = std::min(x0 + 1, w - 1);
        int y1 = std::min(y0 + 1, h - 1);
        double tx = fx - x0;
        double ty = fy - y0;

        int i00 = y0 * w + x0;
        int i10 = y0 * w + x1;
        int i01 = y1 * w + x0;
        int i11 = y1 * w + x1;

        double du0 = du[i00] + (du[i10] - du[i00]) * tx;
        double du1 = du[i01] + (du[i11] - du[i01]) * tx;
        out_du = du0 + (du1 - du0) * ty;

        double dv0 = dv[i00] + (dv[i10] - dv[i00]) * tx;
        double dv1 = dv[i01] + (dv[i11] - dv[i01]) * tx;
        out_dv = dv0 + (dv1 - dv0) * ty;
    }
};

// ============================================================================
// Internal Clustering & Tracking Data
// ============================================================================

struct InternalCluster {
    double x, y;
    double norm_x, norm_y;
    double pre_manual_norm_x, pre_manual_norm_y;
    double mm_x, mm_y;
    double radius;
    double confidence;
    double spread;
    double angle_deg;
    double distance_m;
    uint32_t point_count;
    uint64_t hit_time_ns;
};

struct InternalTrack {
    uint32_t id = 0;
    uint16_t logical_id = 1;
    uint8_t  state = 0;       // 0=NEW, 1=CONFIRMING, 2=ACTIVE, 3=PREDICTED, 4=LOST, 5=ENDED
    uint8_t  triggered = 0;

    // Filtered stage position & kinematics
    double x = 0.0, y = 0.0;
    double vx = 0.0, vy = 0.0;
    double speed = 0.0;
    double raw_x = 0.0, raw_y = 0.0;
    double raw_norm_x = 0.5, raw_norm_y = 0.5;
    double norm_x = 0.5, norm_y = 0.5;
    double pre_manual_norm_x = 0.5, pre_manual_norm_y = 0.5;
    double pred_x = 0.0, pred_y = 0.0;
    double pred_norm_x = 0.5, pred_norm_y = 0.5;
    double mm_x = 0.0, mm_y = 0.0;
    double confidence = 0.5;
    double radius_m = 0.05;
    double dwell_sec = 0.0;
    double uncertainty_mm = 0.0;

    uint32_t point_count = 0;
    uint32_t confirm_count = 1;
    uint32_t age_frames = 0;
    uint32_t missed_frames = 0;

    // Angular sweep tracking
    double last_angle_deg = 0.0;
    uint64_t created_ns = 0;
    uint64_t last_seen_ns = 0;
    uint64_t last_beam_pass_ns = 0;

    // Smooth inter-sweep kinematic propagation + blend residual
    double prop_x = 0.0, prop_y = 0.0;
    double blend_err_x = 0.0, blend_err_y = 0.0;
    double blend_err_0_x = 0.0, blend_err_0_y = 0.0;
    uint64_t last_prop_ns = 0;
    uint64_t last_update_ns = 0;
    uint8_t last_event_for_udp = 0; // 0=NONE, 1=DOWN, 2=MOVE, 3=UP

    // Filters
    AdaptiveKalman2D kalman;
    OneEuro1D euro_x;
    OneEuro1D euro_y;
    Dema2D dema_stage;
    Dema2D dema_norm;
};

// Hungarian / Kuhn-Munkres for small-to-medium matrices (N, M <= 128)
void kuhn_munkres_solve(int n_rows, int n_cols, const double* cost_mat, int stride,
                        std::vector<std::pair<int, int>>& out_pairs) {
    out_pairs.clear();
    if (n_rows <= 0 || n_cols <= 0) return;

    int dim = std::max(n_rows, n_cols);
    double max_val = 0.0;
    for (int i = 0; i < n_rows; ++i) {
        for (int j = 0; j < n_cols; ++j) {
            if (cost_mat[i * stride + j] > max_val) max_val = cost_mat[i * stride + j];
        }
    }
    double pad_cost = (max_val > 0.0 ? max_val : 1.0) * 100.0 + 1000.0;

    std::vector<double> c_pad((dim + 1) * (dim + 1), pad_cost);
    for (int i = 0; i < n_rows; ++i) {
        for (int j = 0; j < n_cols; ++j) {
            c_pad[(i + 1) * (dim + 1) + (j + 1)] = cost_mat[i * stride + j];
        }
    }

    // Row min reduction
    for (int i = 1; i <= dim; ++i) {
        double rmin = c_pad[i * (dim + 1) + 1];
        for (int j = 2; j <= dim; ++j) rmin = std::min(rmin, c_pad[i * (dim + 1) + j]);
        for (int j = 1; j <= dim; ++j) c_pad[i * (dim + 1) + j] -= rmin;
    }
    // Col min reduction
    for (int j = 1; j <= dim; ++j) {
        double cmin = c_pad[1 * (dim + 1) + j];
        for (int i = 2; i <= dim; ++i) cmin = std::min(cmin, c_pad[i * (dim + 1) + j]);
        for (int i = 1; i <= dim; ++i) c_pad[i * (dim + 1) + j] -= cmin;
    }

    std::vector<double> u(dim + 1, 0.0), v(dim + 1, 0.0), minv(dim + 1, 0.0);
    std::vector<int> p(dim + 1, 0), way(dim + 1, 0);
    std::vector<uint8_t> used(dim + 1, 0);

    for (int i = 1; i <= dim; ++i) {
        p[0] = i;
        int j0 = 0;
        std::fill(minv.begin(), minv.end(), 1e30);
        std::fill(used.begin(), used.end(), static_cast<uint8_t>(0));

        do {
            used[j0] = 1;
            int i0 = p[j0];
            double delta = 1e30;
            int j1 = 0;
            for (int j = 1; j <= dim; ++j) {
                if (!used[j]) {
                    double cur = c_pad[i0 * (dim + 1) + j] - u[i0] - v[j];
                    if (cur < minv[j]) {
                        minv[j] = cur;
                        way[j] = j0;
                    }
                    if (minv[j] < delta) {
                        delta = minv[j];
                        j1 = j;
                    }
                }
            }
            for (int j = 0; j <= dim; ++j) {
                if (used[j]) {
                    u[p[j]] += delta;
                    v[j] -= delta;
                } else {
                    minv[j] -= delta;
                }
            }
            j0 = j1;
        } while (p[j0] != 0);

        do {
            int j1 = way[j0];
            p[j0] = p[j1];
            j0 = j1;
        } while (j0 != 0);
    }

    for (int j = 1; j <= dim; ++j) {
        int i = p[j];
        if (i >= 1 && i <= n_rows && j >= 1 && j <= n_cols) {
            out_pairs.emplace_back(i - 1, j - 1);
        }
    }
    std::sort(out_pairs.begin(), out_pairs.end());
}

} // namespace

// ============================================================================
// Main Native LidarEngine Class
// ============================================================================

class LidarEngine {
public:
    LidarEngine() {
        timeBeginPeriod(1);
        WSADATA wsa;
        WSAStartup(MAKEWORD(2, 2), &wsa);

        std::memset(&cfg_, 0, sizeof(cfg_));
        // Safe defaults
        cfg_.min_distance_m = 0.10f;
        cfg_.max_distance_m = 12.0f;
        cfg_.min_intensity = 10;
        cfg_.near_noise_filter = 1;
        cfg_.drop_background = 1;
        cfg_.range_scale_factor = 1.0f;
        cfg_.r00 = 1.0f; cfg_.r11 = 1.0f;
        cfg_.rect_min_x = -2.0f; cfg_.rect_max_x = 2.0f;
        cfg_.rect_min_y = -2.0f; cfg_.rect_max_y = 2.0f;
        cfg_.disp_w_mm = 2000.0f; cfg_.disp_h_mm = 1125.0f;
        cfg_.res_w = 1920; cfg_.res_h = 1080;
        cfg_.canvas_w = 1920; cfg_.canvas_h = 1080;
        cfg_.cluster_distance_m = 0.09f;
        cfg_.dbscan_epsilon_m = 0.08f;
        cfg_.dbscan_min_samples = 2;
        cfg_.min_cluster_points = 2;
        cfg_.max_cluster_radius_m = 0.35f;
        cfg_.hand_merge_distance_m = 0.16f;
        cfg_.max_hand_spread_m = 0.25f;
        cfg_.abd_lambda_deg = 12.0f;
        cfg_.abd_sigma_r_m = 0.015f;
        cfg_.abd_max_gap_m = 0.35f;
        cfg_.smoothing_factor = 0.45f;
        cfg_.kalman_process_noise = 0.8f;
        cfg_.kalman_fast_process_noise = 22.0f;
        cfg_.kalman_meas_noise = 0.006f;
        cfg_.one_euro_min_cutoff = 1.6f;
        cfg_.one_euro_beta = 0.06f;
        cfg_.one_euro_d_cutoff = 1.0f;
        cfg_.deadzone_base_m = 0.002f;
        cfg_.deadzone_velocity_scale = 0.5f;
        cfg_.confidence_instant_confirm = 0;
        cfg_.association_max_dist_m = 0.60f;
        cfg_.jump_threshold_m = 0.15f;
        cfg_.confirmation_frames = 2;
        cfg_.max_missed_frames = 4;
        cfg_.lost_timeout_sec = 0.35f;
        cfg_.dwell_trigger_sec = 0.8f;
        cfg_.kinematic_decay_rate = 4.0f;
        cfg_.correction_blend_ms = 16.0f;
        cfg_.streaming_sector_mode = 1;
        cfg_.sector_flush_deg = 28.0f;
        cfg_.udp_enabled = 1;
        cfg_.udp_format = 0;
        cfg_.udp_port = 9000;
        cfg_.udp_rate_hz = 120;
        std::snprintf(cfg_.udp_host, sizeof(cfg_.udp_host), "127.0.0.1");

        fresh_udp_event_ = CreateEventW(nullptr, FALSE, FALSE, nullptr);
        serial_rx_buf_.reserve(65536);
        active_stage_pts_.reserve(kMaxFramePoints);
        latest_snapshot_pts_.reserve(kMaxFramePoints);
        sector_accum_pts_.reserve(1024);
        tracks_.reserve(kMaxTracks);
        scratch_clusters_.reserve(128);
        scratch_events_.reserve(kMaxEventsPerStep);
    }

    ~LidarEngine() {
        stop_serial();
        stop_udp_loop();
        close_udp_socket();
        if (fresh_udp_event_) CloseHandle(fresh_udp_event_);
        WSACleanup();
        timeEndPeriod(1);
    }

    void set_config(const NativeEngineConfig& c) {
        std::lock_guard<std::mutex> lk(cfg_mtx_);
        bool udp_changed = (c.udp_port != cfg_.udp_port ||
                            std::strncmp(c.udp_host, cfg_.udp_host, sizeof(cfg_.udp_host)) != 0 ||
                            c.udp_enabled != cfg_.udp_enabled);
        cfg_ = c;
        if (udp_changed) {
            close_udp_socket();
            if (cfg_.udp_enabled) open_udp_socket_locked();
        }
        recompute_zone_roi_locked();
    }

    void set_background(const float* medians_m, const float* stds_m, const uint32_t* hits,
                        int32_t num_bins, float default_tol_m, uint8_t calibrated) {
        std::lock_guard<std::mutex> lk(cfg_mtx_);
        if (!calibrated || !medians_m || !stds_m || !hits || num_bins <= 0 || num_bins > kMaxBgBins) {
            bg_calibrated_ = false;
            bg_num_bins_ = 0;
            return;
        }
        bg_num_bins_ = num_bins;
        bg_bin_res_deg_ = 360.0 / static_cast<double>(num_bins);
        bg_default_tol_m_ = std::max(0.005, static_cast<double>(default_tol_m));
        bg_medians_.assign(medians_m, medians_m + num_bins);
        bg_stds_.assign(stds_m, stds_m + num_bins);
        bg_hits_.assign(hits, hits + num_bins);
        bg_calibrated_ = true;
    }

    void set_warp_lut(int32_t lut_type, int32_t gw, int32_t gh, float u0, float u1, float v0, float v1,
                      const float* du, const float* dv) {
        std::lock_guard<std::mutex> lk(cfg_mtx_);
        if (lut_type == 0) {
            local_warp_lut_.set(gw, gh, u0, u1, v0, v1, du, dv);
        } else {
            manual_grid_lut_.set(gw, gh, u0, u1, v0, v1, du, dv);
        }
    }

    void reset_tracker() {
        std::lock_guard<std::mutex> lk(state_mtx_);
        tracks_.clear();
        next_track_id_ = 1;
        pending_events_.clear();
    }

    int32_t start_serial(const char* port_name, int32_t baudrate, uint8_t send_start_cmd) {
        stop_serial();
        if (!port_name || !port_name[0]) return 0;
        {
            std::lock_guard<std::mutex> lk(cfg_mtx_);
            serial_port_name_ = port_name;
            serial_baudrate_ = baudrate > 0 ? baudrate : 230400;
            send_start_cmd_ = (send_start_cmd != 0);
        }
        serial_running_.store(true, std::memory_order_release);
        serial_thread_ = std::thread(&LidarEngine::serial_loop, this);
        return 1;
    }

    void stop_serial() {
        serial_running_.store(false, std::memory_order_release);
        if (serial_thread_.joinable()) {
            serial_thread_.join();
        }
        is_serial_connected_.store(false, std::memory_order_release);
        is_streaming_.store(false, std::memory_order_release);
    }

    void start_udp_loop() {
        if (udp_running_.load(std::memory_order_acquire)) return;
        udp_running_.store(true, std::memory_order_release);
        udp_thread_ = std::thread(&LidarEngine::udp_loop, this);
    }

    void stop_udp_loop() {
        udp_running_.store(false, std::memory_order_release);
        if (fresh_udp_event_) SetEvent(fresh_udp_event_);
        if (udp_thread_.joinable()) {
            udp_thread_.join();
        }
    }

    int32_t send_test_udp() {
        NativeEngineConfig local_cfg;
        {
            std::lock_guard<std::mutex> lk(cfg_mtx_);
            local_cfg = cfg_;
        }
        std::lock_guard<std::mutex> lk(udp_mtx_);
        if (!udp_sock_valid_) {
            if (!open_udp_socket_locked()) return 0;
        }
        uint32_t seq = udp_seq_.fetch_add(1, std::memory_order_relaxed) + 1;
        char buf[512];
        int n = 0;
        if (local_cfg.udp_format == 1) {
            LstpHeader hdr{};
            hdr.magic[0] = 'L'; hdr.magic[1] = 'S'; hdr.magic[2] = 'T'; hdr.magic[3] = 'P';
            hdr.version = 1;
            hdr.flags = local_cfg.sub_region_enabled ? 1 : 0;
            hdr.touch_count = 1;
            hdr.seq = seq;
            hdr.timestamp_us = qpc_now_ns() / 1000ULL;
            hdr.output_fps_x10 = static_cast<uint16_t>(std::clamp(local_cfg.udp_rate_hz * 10, 0, 65535));
            hdr.sensor_hz_x10 = 100;
            int32_t cw = local_cfg.sub_region_enabled && local_cfg.canvas_w > 0 ? local_cfg.canvas_w : local_cfg.res_w;
            int32_t ch = local_cfg.sub_region_enabled && local_cfg.canvas_h > 0 ? local_cfg.canvas_h : local_cfg.res_h;
            hdr.canvas_w = static_cast<uint16_t>(std::clamp(cw, 1, 65535));
            hdr.canvas_h = static_cast<uint16_t>(std::clamp(ch, 1, 65535));
            hdr.offset_x = static_cast<int16_t>(local_cfg.sub_region_enabled ? local_cfg.touch_offset_x : 0);
            hdr.offset_y = static_cast<int16_t>(local_cfg.sub_region_enabled ? local_cfg.touch_offset_y : 0);
            LstpTouch rec{};
            rec.id = 999;
            rec.logical_id = 1;
            rec.state = 2; // ACTIVE
            rec.event_type = 2; // MOVE
            rec.norm_x = 0.5f;
            rec.norm_y = 0.5f;
            rec.screen_x = local_cfg.res_w / 2;
            rec.screen_y = local_cfg.res_h / 2;
            rec.canvas_x = hdr.offset_x + rec.screen_x;
            rec.canvas_y = hdr.offset_y + rec.screen_y;
            rec.canvas_norm_x = local_cfg.sub_region_enabled
                ? std::clamp(static_cast<float>(rec.canvas_x) / static_cast<float>(std::max(1, cw - 1)), 0.0f, 1.0f)
                : 0.5f;
            rec.canvas_norm_y = local_cfg.sub_region_enabled
                ? std::clamp(static_cast<float>(rec.canvas_y) / static_cast<float>(std::max(1, ch - 1)), 0.0f, 1.0f)
                : 0.5f;
            rec.mm_x = local_cfg.disp_w_mm * 0.5f;
            rec.mm_y = local_cfg.disp_h_mm * 0.5f;
            rec.confidence = 1.0f;
            rec.radius_m = 0.05f;
            std::memcpy(buf, &hdr, sizeof(LstpHeader));
            std::memcpy(buf + sizeof(LstpHeader), &rec, sizeof(LstpTouch));
            n = static_cast<int>(sizeof(LstpHeader) + sizeof(LstpTouch));
        } else {
            n = std::snprintf(buf, sizeof(buf),
                "{\"type\":\"touches\",\"source\":\"LidarStage\",\"test\":true,\"seq\":%u,\"time\":%.4f,\"track_count\":0,\"touches\":[],\"events\":[]}",
                seq, unix_now_sec());
        }
        int sent = ::sendto(udp_sock_, buf, n, 0,
            reinterpret_cast<const sockaddr*>(&udp_dest_addr_), sizeof(udp_dest_addr_));
        if (sent == SOCKET_ERROR) {
            record_udp_error_locked("Test UDP sendto failed");
            return 0;
        }
        udp_packets_sent_.fetch_add(1, std::memory_order_relaxed);
        return 1;
    }

    // Feed raw serial bytes (also usable directly for testing!)
    int32_t feed_serial_bytes(const uint8_t* data, int32_t len, uint64_t arrival_ns) {
        if (!data || len <= 0) return 0;
        if (arrival_ns == 0) arrival_ns = qpc_now_ns();

        bytes_received_.fetch_add(static_cast<uint64_t>(len), std::memory_order_relaxed);
        size_t old_sz = serial_rx_buf_.size();
        if (old_sz + static_cast<size_t>(len) > 65536) {
            size_t drop = (old_sz + static_cast<size_t>(len)) - 65536;
            if (drop >= old_sz) {
                discarded_bytes_.fetch_add(old_sz, std::memory_order_relaxed);
                serial_rx_buf_.clear();
            } else {
                serial_rx_buf_.erase(serial_rx_buf_.begin(), serial_rx_buf_.begin() + drop);
                discarded_bytes_.fetch_add(drop, std::memory_order_relaxed);
            }
        }
        serial_rx_buf_.insert(serial_rx_buf_.end(), data, data + len);

        int32_t decoded_count = 0;
        size_t cursor = 0;
        const size_t buf_len = serial_rx_buf_.size();

        NativeEngineConfig local_cfg;
        {
            std::lock_guard<std::mutex> lk(cfg_mtx_);
            local_cfg = cfg_;
        }

        while (buf_len - cursor >= kMaxPacketSize) {
            if (serial_rx_buf_[cursor] != kPkgHeader) {
                const uint8_t* found = static_cast<const uint8_t*>(
                    std::memchr(&serial_rx_buf_[cursor], kPkgHeader, buf_len - cursor));
                if (!found) {
                    discarded_bytes_.fetch_add(buf_len - cursor, std::memory_order_relaxed);
                    cursor = buf_len;
                    break;
                }
                size_t next_pos = static_cast<size_t>(found - serial_rx_buf_.data());
                discarded_bytes_.fetch_add(next_pos - cursor, std::memory_order_relaxed);
                cursor = next_pos;
                if (buf_len - cursor < kMaxPacketSize) break;
            }
            if (serial_rx_buf_[cursor + 1] != kDataPkgInfo) {
                discarded_bytes_.fetch_add(1, std::memory_order_relaxed);
                cursor += 1;
                continue;
            }

            const uint8_t* pkt = &serial_rx_buf_[cursor];
            packets_received_.fetch_add(1, std::memory_order_relaxed);

            uint8_t expected_crc = pkt[46];
            uint8_t computed_crc = cal_crc8(pkt, 46);
            if (computed_crc != expected_crc) {
                crc_failures_.fetch_add(1, std::memory_order_relaxed);
                cursor += 1;
                continue;
            }

            cursor += kMaxPacketSize;
            packets_decoded_.fetch_add(1, std::memory_order_relaxed);
            decoded_count++;

            uint16_t speed_dps = static_cast<uint16_t>(pkt[2]) | (static_cast<uint16_t>(pkt[3]) << 8);
            uint16_t start_raw = static_cast<uint16_t>(pkt[4]) | (static_cast<uint16_t>(pkt[5]) << 8);
            uint16_t end_raw   = static_cast<uint16_t>(pkt[42]) | (static_cast<uint16_t>(pkt[43]) << 8);

            double speed_hz = (speed_dps > 0) ? (static_cast<double>(speed_dps) / 360.0) : 10.0;
            last_sensor_hz_.store(static_cast<float>(speed_hz), std::memory_order_relaxed);

            uint32_t diff = (static_cast<uint32_t>(end_raw) + 36000U - static_cast<uint32_t>(start_raw)) % 36000U;
            double step = (static_cast<double>(diff) / 11.0) / 100.0;
            double start_deg = static_cast<double>(start_raw) / 100.0;

            NativeRawPoint pkt_pts[kPointsPerPack];
            int off = 6;
            for (int i = 0; i < kPointsPerPack; ++i) {
                uint16_t dist = static_cast<uint16_t>(pkt[off]) | (static_cast<uint16_t>(pkt[off + 1]) << 8);
                uint8_t inten = pkt[off + 2];
                off += 3;
                double ang = start_deg + i * step;
                if (ang >= 360.0) ang -= 360.0;
                if (dist == 0) invalid_samples_.fetch_add(1, std::memory_order_relaxed);
                pkt_pts[i].angle_deg = static_cast<float>(ang);
                pkt_pts[i].distance_mm = dist;
                pkt_pts[i].intensity = inten;
                pkt_pts[i].flags = (dist > 0) ? 1 : 0;
                pkt_pts[i].timestamp_ns = arrival_ns;
            }

            ingest_decoded_packet(pkt_pts, kPointsPerPack, static_cast<float>(speed_hz), arrival_ns, local_cfg);
        }

        if (cursor > 0) {
            serial_rx_buf_.erase(serial_rx_buf_.begin(), serial_rx_buf_.begin() + cursor);
        }
        return decoded_count;
    }

    // Synchronous full-frame processing entry point (for replay, calibration, and unit tests)
    int32_t process_raw_frame(
        const NativeRawPoint* raw_pts,
        int32_t count,
        float speed_hz,
        uint8_t is_calibrating,
        uint8_t drop_background,
        NativeStagePoint* out_stage_pts,
        int32_t max_stage_pts,
        NativeTrackSnapshot* out_tracks,
        int32_t max_tracks,
        int32_t* out_track_count,
        NativeEventSnapshot* out_events,
        int32_t max_events,
        int32_t* out_event_count
    ) {
        uint64_t t0 = qpc_now_ns();
        NativeEngineConfig local_cfg;
        {
            std::lock_guard<std::mutex> lk(cfg_mtx_);
            local_cfg = cfg_;
            local_cfg.is_calibrating = is_calibrating;
            local_cfg.drop_background = drop_background;
        }
        if (speed_hz > 0.5f) {
            last_sensor_hz_.store(speed_hz, std::memory_order_relaxed);
        }

        active_stage_pts_.clear();
        NativeFilterStats stats{};
        stats.raw_count = (count > 0) ? static_cast<uint32_t>(count) : 0;
        filter_and_project_points(raw_pts, count, local_cfg, active_stage_pts_, stats, t0);

        int32_t n_pts = static_cast<int32_t>(active_stage_pts_.size());
        if (out_stage_pts && max_stage_pts > 0) {
            int32_t copy_n = std::min(n_pts, max_stage_pts);
            std::memcpy(out_stage_pts, active_stage_pts_.data(), copy_n * sizeof(NativeStagePoint));
        }

        // Cluster foreground points
        cluster_points(active_stage_pts_, local_cfg, scratch_clusters_, t0);

        // Full-frame tracker update
        std::vector<NativeTrackSnapshot> track_snaps;
        scratch_events_.clear();
        {
            std::lock_guard<std::mutex> lk(state_mtx_);
            update_tracker_locked(scratch_clusters_, local_cfg, false, 0.0, 360.0, t0, scratch_events_);
            fill_track_snapshots_locked(local_cfg, t0, false, track_snaps);
            latest_snapshot_pts_ = active_stage_pts_;
            last_filter_stats_ = stats;
            last_cluster_count_ = static_cast<uint32_t>(scratch_clusters_.size());
            last_point_count_ = static_cast<uint32_t>(n_pts);
            for (const auto& ev : scratch_events_) {
                if (pending_events_.size() < kMaxEventsPerStep) pending_events_.push_back(ev);
            }
        }

        if (out_tracks && out_track_count && max_tracks > 0) {
            int32_t tc = std::min(static_cast<int32_t>(track_snaps.size()), max_tracks);
            std::memcpy(out_tracks, track_snaps.data(), tc * sizeof(NativeTrackSnapshot));
            *out_track_count = tc;
        } else if (out_track_count) {
            *out_track_count = 0;
        }

        if (out_events && out_event_count && max_events > 0) {
            int32_t ec = std::min(static_cast<int32_t>(scratch_events_.size()), max_events);
            std::memcpy(out_events, scratch_events_.data(), ec * sizeof(NativeEventSnapshot));
            *out_event_count = ec;
        } else if (out_event_count) {
            *out_event_count = 0;
        }

        uint64_t t1 = qpc_now_ns();
        record_timing_sample(static_cast<float>((t1 - t0) * 1e-3), t0);
        last_flush_arrival_ns_.store(t0, std::memory_order_release);
        if (fresh_udp_event_ && !scratch_clusters_.empty()) {
            SetEvent(fresh_udp_event_);
        }
        return n_pts;
    }

    void get_snapshot(
        NativeTrackSnapshot* out_tracks, int32_t max_tracks, int32_t* out_track_count,
        NativeStagePoint* out_points, int32_t max_points, int32_t* out_point_count,
        NativeEngineTelemetry* out_tel
    ) {
        NativeEngineConfig local_cfg;
        {
            std::lock_guard<std::mutex> lk(cfg_mtx_);
            local_cfg = cfg_;
        }
        uint64_t now_ns = qpc_now_ns();
        std::vector<NativeTrackSnapshot> snaps;

        {
            std::lock_guard<std::mutex> lk(state_mtx_);
            fill_track_snapshots_locked(local_cfg, now_ns, true, snaps);

            if (out_tracks && out_track_count && max_tracks > 0) {
                int32_t tc = std::min(static_cast<int32_t>(snaps.size()), max_tracks);
                if (tc > 0) std::memcpy(out_tracks, snaps.data(), tc * sizeof(NativeTrackSnapshot));
                *out_track_count = tc;
            } else if (out_track_count) {
                *out_track_count = 0;
            }

            if (out_points && out_point_count && max_points > 0) {
                int32_t pc = std::min(static_cast<int32_t>(latest_snapshot_pts_.size()), max_points);
                if (pc > 0) std::memcpy(out_points, latest_snapshot_pts_.data(), pc * sizeof(NativeStagePoint));
                *out_point_count = pc;
            } else if (out_point_count) {
                *out_point_count = 0;
            }

            if (out_tel) {
                std::memset(out_tel, 0, sizeof(NativeEngineTelemetry));
                out_tel->bytes_received = bytes_received_.load(std::memory_order_relaxed);
                out_tel->packets_received = packets_received_.load(std::memory_order_relaxed);
                out_tel->packets_decoded = packets_decoded_.load(std::memory_order_relaxed);
                out_tel->crc_failures = crc_failures_.load(std::memory_order_relaxed);
                out_tel->discarded_bytes = discarded_bytes_.load(std::memory_order_relaxed);
                out_tel->invalid_samples = invalid_samples_.load(std::memory_order_relaxed);
                out_tel->completed_scans = completed_scans_.load(std::memory_order_relaxed);
                out_tel->sector_flushes = sector_flushes_.load(std::memory_order_relaxed);
                out_tel->udp_packets_sent = udp_packets_sent_.load(std::memory_order_relaxed);
                out_tel->udp_send_errors = udp_send_errors_.load(std::memory_order_relaxed);
                out_tel->reconnect_count = reconnect_count_.load(std::memory_order_relaxed);
                out_tel->is_serial_connected = is_serial_connected_.load(std::memory_order_relaxed) ? 1 : 0;
                out_tel->is_streaming = is_streaming_.load(std::memory_order_relaxed) ? 1 : 0;
                out_tel->sensor_hz = last_sensor_hz_.load(std::memory_order_relaxed);
                out_tel->measured_udp_hz = measured_udp_hz_.load(std::memory_order_relaxed);
                out_tel->processing_us_last = proc_us_last_.load(std::memory_order_relaxed);
                out_tel->processing_us_p50 = proc_us_p50_.load(std::memory_order_relaxed);
                out_tel->processing_us_p95 = proc_us_p95_.load(std::memory_order_relaxed);
                out_tel->frame_interval_ms_mean = frame_interval_ms_mean_.load(std::memory_order_relaxed);
                out_tel->serial_to_udp_ms_last = serial_to_udp_ms_last_.load(std::memory_order_relaxed);
                out_tel->last_point_count = last_point_count_;
                out_tel->last_cluster_count = last_cluster_count_;
                out_tel->active_track_count = static_cast<uint32_t>(
                    std::count_if(snaps.begin(), snaps.end(), [](const NativeTrackSnapshot& s) {
                        return s.state == 1 || s.state == 2 || s.state == 3;
                    }));
                out_tel->filter_stats = last_filter_stats_;
                std::memcpy(out_tel->last_udp_error, last_udp_error_, sizeof(out_tel->last_udp_error));
                out_tel->last_udp_error[sizeof(out_tel->last_udp_error) - 1] = '\0';
            }
        }
    }

    int32_t build_udp_packet(uint8_t format, uint8_t* out_buf, int32_t max_buf_len) {
        if (!out_buf || max_buf_len <= 64) return 0;
        NativeEngineConfig local_cfg;
        {
            std::lock_guard<std::mutex> lk(cfg_mtx_);
            local_cfg = cfg_;
        }
        uint64_t now_ns = qpc_now_ns();
        std::vector<NativeTrackSnapshot> snaps;
        std::vector<NativeEventSnapshot> events;

        {
            std::lock_guard<std::mutex> lk(state_mtx_);
            fill_track_snapshots_locked(local_cfg, now_ns, true, snaps);
            events.swap(pending_events_);
        }

        // Filter to active/confirming/predicted touches (plus any recent touch_up events)
        std::vector<const NativeTrackSnapshot*> active;
        active.reserve(snaps.size());
        for (const auto& s : snaps) {
            if (s.state == 1 || s.state == 2 || s.state == 3) {
                active.push_back(&s);
            }
        }

        uint32_t seq = udp_seq_.fetch_add(1, std::memory_order_relaxed) + 1;
        float out_fps = measured_udp_hz_.load(std::memory_order_relaxed);
        if (out_fps <= 0.1f) out_fps = static_cast<float>(local_cfg.udp_rate_hz);
        float sens_hz = last_sensor_hz_.load(std::memory_order_relaxed);

        if (format == 1) {
            // BINARY "LSTP" v1 (Active/Confirming/Predicted touches + edge-preserving touch_up records)
            std::vector<const NativeEventSnapshot*> up_events;
            for (const auto& ev : events) {
                if (ev.event_type == 3) { // touch_up
                    bool already_in_active = false;
                    for (const auto* s : active) {
                        if (s->id == ev.track_id) { already_in_active = true; break; }
                    }
                    if (!already_in_active) up_events.push_back(&ev);
                }
            }

            size_t desired_cnt = std::min<size_t>(active.size() + up_events.size(), 255);
            uint16_t cnt = static_cast<uint16_t>(desired_cnt);
            int32_t total_bytes = static_cast<int32_t>(sizeof(LstpHeader) + cnt * sizeof(LstpTouch));
            if (total_bytes > max_buf_len) {
                cnt = static_cast<uint16_t>((max_buf_len - sizeof(LstpHeader)) / sizeof(LstpTouch));
                total_bytes = static_cast<int32_t>(sizeof(LstpHeader) + cnt * sizeof(LstpTouch));
            }
            LstpHeader hdr{};
            hdr.magic[0] = 'L'; hdr.magic[1] = 'S'; hdr.magic[2] = 'T'; hdr.magic[3] = 'P';
            hdr.version = 1;
            hdr.flags = local_cfg.sub_region_enabled ? 1 : 0;
            hdr.touch_count = cnt;
            hdr.seq = seq;
            hdr.timestamp_us = now_ns / 1000ULL;
            hdr.output_fps_x10 = static_cast<uint16_t>(std::clamp(out_fps * 10.0f, 0.0f, 65535.0f));
            hdr.sensor_hz_x10 = static_cast<uint16_t>(std::clamp(sens_hz * 10.0f, 0.0f, 65535.0f));
            int32_t cw = local_cfg.sub_region_enabled && local_cfg.canvas_w > 0 ? local_cfg.canvas_w : local_cfg.res_w;
            int32_t ch = local_cfg.sub_region_enabled && local_cfg.canvas_h > 0 ? local_cfg.canvas_h : local_cfg.res_h;
            hdr.canvas_w = static_cast<uint16_t>(std::clamp(cw, 1, 65535));
            hdr.canvas_h = static_cast<uint16_t>(std::clamp(ch, 1, 65535));
            hdr.offset_x = static_cast<int16_t>(local_cfg.sub_region_enabled ? local_cfg.touch_offset_x : 0);
            hdr.offset_y = static_cast<int16_t>(local_cfg.sub_region_enabled ? local_cfg.touch_offset_y : 0);
            std::memcpy(out_buf, &hdr, sizeof(LstpHeader));

            int32_t ox = local_cfg.sub_region_enabled ? local_cfg.touch_offset_x : 0;
            int32_t oy = local_cfg.sub_region_enabled ? local_cfg.touch_offset_y : 0;
            float inv_cw = 1.0f / static_cast<float>(std::max(1, cw - 1));
            float inv_ch = 1.0f / static_cast<float>(std::max(1, ch - 1));

            uint8_t* ptr = out_buf + sizeof(LstpHeader);
            uint16_t written = 0;
            for (size_t i = 0; i < active.size() && written < cnt; ++i, ++written) {
                const NativeTrackSnapshot* s = active[i];
                LstpTouch rec{};
                rec.id = s->id;
                rec.logical_id = s->logical_id;
                rec.state = s->state;
                rec.event_type = 2; // MOVE
                for (const auto& ev : events) {
                    if (ev.track_id == s->id && (ev.event_type == 1 || ev.event_type == 2)) {
                        rec.event_type = ev.event_type;
                        break;
                    }
                }
                rec.norm_x = s->norm_x;
                rec.norm_y = s->norm_y;
                rec.canvas_norm_x = s->canvas_norm_x;
                rec.canvas_norm_y = s->canvas_norm_y;
                rec.stage_x = s->x;
                rec.stage_y = s->y;
                rec.mm_x = s->mm_x;
                rec.mm_y = s->mm_y;
                rec.vx = s->vx;
                rec.vy = s->vy;
                rec.speed = s->speed;
                rec.confidence = s->confidence;
                rec.dwell_sec = s->dwell_sec;
                rec.radius_m = s->radius_m;
                rec.screen_x = s->screen_x;
                rec.screen_y = s->screen_y;
                rec.canvas_x = s->canvas_x;
                rec.canvas_y = s->canvas_y;
                std::memcpy(ptr, &rec, sizeof(LstpTouch));
                ptr += sizeof(LstpTouch);
            }
            for (size_t i = 0; i < up_events.size() && written < cnt; ++i, ++written) {
                const NativeEventSnapshot* ev = up_events[i];
                LstpTouch rec{};
                rec.id = ev->track_id;
                rec.logical_id = ev->logical_id;
                rec.state = 5; // ENDED
                rec.event_type = 3; // UP
                rec.norm_x = ev->norm_x;
                rec.norm_y = ev->norm_y;
                rec.screen_x = static_cast<int32_t>(std::llround(ev->norm_x * std::max(1, local_cfg.res_w - 1)));
                rec.screen_y = static_cast<int32_t>(std::llround(ev->norm_y * std::max(1, local_cfg.res_h - 1)));
                rec.canvas_x = ox + rec.screen_x;
                rec.canvas_y = oy + rec.screen_y;
                rec.canvas_norm_x = std::clamp(rec.canvas_x * inv_cw, 0.0f, 1.0f);
                rec.canvas_norm_y = std::clamp(rec.canvas_y * inv_ch, 0.0f, 1.0f);
                rec.stage_x = ev->x;
                rec.stage_y = ev->y;
                rec.mm_x = ev->mm_x;
                rec.mm_y = ev->mm_y;
                rec.confidence = ev->confidence;
                rec.dwell_sec = ev->dwell_sec;
                std::memcpy(ptr, &rec, sizeof(LstpTouch));
                ptr += sizeof(LstpTouch);
            }
            return total_bytes;
        }

        // COMPACT JSON FORMAT (Single clean touches[] schema, compatible with Unity/TD/Unreal)
        auto state_str = [](uint8_t st) -> const char* {
            switch (st) {
                case 0: return "NEW";
                case 1: return "CONFIRMING";
                case 2: return "ACTIVE";
                case 3: return "PREDICTED";
                case 4: return "LOST";
                default: return "ENDED";
            }
        };
        auto ev_str = [](uint8_t et) -> const char* {
            switch (et) {
                case 1: return "touch_down";
                case 2: return "touch_move";
                case 3: return "touch_up";
                case 4: return "enter";
                case 5: return "exit";
                case 6: return "trigger";
                default: return "move";
            }
        };

        int cw = local_cfg.sub_region_enabled && local_cfg.canvas_w > 0 ? local_cfg.canvas_w : local_cfg.res_w;
        int ch = local_cfg.sub_region_enabled && local_cfg.canvas_h > 0 ? local_cfg.canvas_h : local_cfg.res_h;
        int ox = local_cfg.sub_region_enabled ? local_cfg.touch_offset_x : 0;
        int oy = local_cfg.sub_region_enabled ? local_cfg.touch_offset_y : 0;

        char* p = reinterpret_cast<char*>(out_buf);
        int rem = max_buf_len - 1;
        int n = std::snprintf(
            p, rem,
            "{\"type\":\"touches\",\"seq\":%u,\"time\":%.4f,\"fps\":%.1f,\"sensor_hz\":%.1f,"
            "\"latency_ms\":%.2f,\"track_count\":%zu,\"touches\":[",
            seq, unix_now_sec(), out_fps, sens_hz,
            proc_us_last_.load(std::memory_order_relaxed) * 0.001f, active.size());
        if (n < 0 || n >= rem) return 0;
        p += n; rem -= n;

        for (size_t i = 0; i < active.size(); ++i) {
            const NativeTrackSnapshot* s = active[i];
            int wn = std::snprintf(
                p, rem,
                "%s{\"id\":%u,\"logical_id\":%u,\"norm_x\":%.5f,\"norm_y\":%.5f,"
                "\"mm_x\":%.1f,\"mm_y\":%.1f,\"screen_x\":%d,\"screen_y\":%d,"
                "\"canvas_x\":%d,\"canvas_y\":%d,\"canvas_norm_x\":%.5f,\"canvas_norm_y\":%.5f,"
                "\"stage_x\":%.4f,\"stage_y\":%.4f,\"vx\":%.3f,\"vy\":%.3f,\"speed\":%.3f,"
                "\"confidence\":%.2f,\"state\":\"%s\"}",
                (i > 0 ? "," : ""),
                s->id, s->logical_id, s->norm_x, s->norm_y,
                s->mm_x, s->mm_y, s->screen_x, s->screen_y,
                s->canvas_x, s->canvas_y, s->canvas_norm_x, s->canvas_norm_y,
                s->x, s->y, s->vx, s->vy, s->speed,
                s->confidence, state_str(s->state));
            if (wn < 0 || wn >= rem) break;
            p += wn; rem -= wn;
        }

        n = std::snprintf(p, rem, "],\"events\":[");
        if (n < 0 || n >= rem) return 0;
        p += n; rem -= n;

        bool first_ev = true;
        for (const auto& ev : events) {
            // Emit lifecycle events (touch_down, touch_up, trigger) + only skip spamming touch_move in JSON events[]
            // since continuous positions are already in touches[]
            if (ev.event_type == 2) continue;
            int wn = std::snprintf(
                p, rem,
                "%s{\"type\":\"%s\",\"track_id\":%u,\"logical_id\":%u,"
                "\"norm_x\":%.4f,\"norm_y\":%.4f,\"mm_x\":%.1f,\"mm_y\":%.1f,"
                "\"x\":%.3f,\"y\":%.3f,\"confidence\":%.2f}",
                (!first_ev ? "," : ""),
                ev_str(ev.event_type), ev.track_id, ev.logical_id,
                ev.norm_x, ev.norm_y, ev.mm_x, ev.mm_y,
                ev.x, ev.y, ev.confidence);
            if (wn < 0 || wn >= rem) break;
            p += wn; rem -= wn;
            first_ev = false;
        }

        n = std::snprintf(
            p, rem,
            "],\"canvas\":{\"width\":%d,\"height\":%d,\"touch_offset_x\":%d,\"touch_offset_y\":%d,\"sub_region_enabled\":%s}}",
            cw, ch, ox, oy, local_cfg.sub_region_enabled ? "true" : "false");
        if (n < 0 || n >= rem) return 0;
        p += n;

        return static_cast<int32_t>(p - reinterpret_cast<char*>(out_buf));
    }

private:
    // ========================================================================
    // Zone Angular Span Precomputation
    // ========================================================================
    void recompute_zone_roi_locked() {
        // Compute sensor-frame angular bounding span covering the physical interaction zone
        // so sector streaming can skip dead air behind flat LED walls!
        has_zone_arc_ = false;
        if (cfg_.is_calibrating) return;

        double xs[4], ys[4];
        if (cfg_.zone_shape == 0) {
            double minx = std::min(cfg_.rect_min_x, cfg_.rect_max_x) - 0.15;
            double maxx = std::max(cfg_.rect_min_x, cfg_.rect_max_x) + 0.15;
            double miny = std::min(cfg_.rect_min_y, cfg_.rect_max_y) - 0.15;
            double maxy = std::max(cfg_.rect_min_y, cfg_.rect_max_y) + 0.15;
            xs[0] = minx; ys[0] = miny;
            xs[1] = maxx; ys[1] = miny;
            xs[2] = maxx; ys[2] = maxy;
            xs[3] = minx; ys[3] = maxy;
            // If sensor is INSIDE the expanded zone box, it sees all 360 deg
            if (cfg_.mount_x >= minx && cfg_.mount_x <= maxx &&
                cfg_.mount_y >= miny && cfg_.mount_y <= maxy) {
                return;
            }
        } else {
            double dx = cfg_.mount_x - cfg_.circle_cx;
            double dy = cfg_.mount_y - cfg_.circle_cy;
            double r = std::max(0.05, static_cast<double>(cfg_.circle_r) + 0.15);
            if (dx * dx + dy * dy <= r * r) return;
            xs[0] = cfg_.circle_cx - r; ys[0] = cfg_.circle_cy - r;
            xs[1] = cfg_.circle_cx + r; ys[1] = cfg_.circle_cy - r;
            xs[2] = cfg_.circle_cx + r; ys[2] = cfg_.circle_cy + r;
            xs[3] = cfg_.circle_cx - r; ys[3] = cfg_.circle_cy + r;
        }

        // Convert the 4 corners into raw sensor polar angles (approximate inverse of Tier 3 + Tier 2)
        double det_r = cfg_.r00 * cfg_.r11 - cfg_.r01 * cfg_.r10;
        if (std::fabs(det_r) < 1e-6) return;
        double inv_det = 1.0 / det_r;

        double angs[4];
        for (int i = 0; i < 4; ++i) {
            double sx = xs[i] - cfg_.mount_x;
            double sy = ys[i] - cfg_.mount_y;
            double rx = (cfg_.r11 * sx - cfg_.r01 * sy) * inv_det;
            double ry = (-cfg_.r10 * sx + cfg_.r00 * sy) * inv_det;
            if (cfg_.flip_x) rx = -rx;
            if (cfg_.flip_y) ry = -ry;
            double cal_ang = wrap_deg_360(std::atan2(ry, rx) * kRadToDeg);
            double raw_ang = cfg_.ccw_reversed ? wrap_deg_360(360.0 - cal_ang) : cal_ang;
            raw_ang = wrap_deg_360(raw_ang - cfg_.angle_offset_deg);
            angs[i] = raw_ang;
        }
        std::sort(angs, angs + 4);
        double max_gap = -1.0;
        int gap_idx = 0;
        for (int i = 0; i < 4; ++i) {
            double nxt = (i < 3) ? angs[i + 1] : (angs[0] + 360.0);
            double gap = nxt - angs[i];
            if (gap > max_gap) {
                max_gap = gap;
                gap_idx = i;
            }
        }
        if (max_gap > 35.0) {
            zone_arc_start_deg_ = wrap_deg_360(angs[(gap_idx + 1) % 4] - 12.0);
            zone_arc_end_deg_ = wrap_deg_360(angs[gap_idx] + 12.0);
            zone_arc_span_deg_ = angle_diff_cw(zone_arc_start_deg_, zone_arc_end_deg_);
            has_zone_arc_ = (zone_arc_span_deg_ > 20.0 && zone_arc_span_deg_ < 330.0);
        }
    }

    // ========================================================================
    // Tier 1-4 Point Pipeline
    // ========================================================================
    void project_single_point(const NativeRawPoint& pt, const NativeEngineConfig& c,
                              double min_zx, double max_zx, double min_zy, double max_zy,
                              double circle_r_sq, double zone_w, double zone_h,
                              double cal_off_x_norm, double cal_off_y_norm,
                              double& last_valid_dist_m, bool& has_last_dist,
                              NativeFilterStats& stats, std::vector<NativeStagePoint>& out_pts) const {
        if (pt.distance_mm == 0) {
            stats.rejected_invalid++;
            return;
        }
        double min_mm = static_cast<double>(std::llround(static_cast<double>(c.min_distance_m) * 1000.0));
        double max_mm = static_cast<double>(std::llround(static_cast<double>(c.max_distance_m) * 1000.0));
        if (pt.distance_mm < min_mm || pt.distance_mm > max_mm) {
            stats.rejected_distance++;
            return;
        }
        if (static_cast<int32_t>(pt.intensity) < c.min_intensity) {
            stats.rejected_intensity++;
            return;
        }
        if (c.near_noise_filter && pt.distance_mm < 30) {
            stats.rejected_near_noise++;
            return;
        }
        if (c.enable_angular_roi) {
            double amin = wrap_deg_360(c.angle_min_deg);
            double amax = wrap_deg_360(c.angle_max_deg);
            double ang = wrap_deg_360(pt.angle_deg);
            bool in_roi = (amin <= amax) ? (ang >= amin && ang <= amax) : (ang >= amin || ang <= amax);
            if (!in_roi) {
                stats.rejected_angular_roi++;
                return;
            }
        }

        // Tier 2: Sensor Master
        double dist_m = (pt.distance_mm * 0.001) * c.range_scale_factor;
        double cal_ang = wrap_deg_360(static_cast<double>(pt.angle_deg) + c.angle_offset_deg);
        if (c.ccw_reversed) {
            cal_ang = wrap_deg_360(360.0 - cal_ang);
        }
        double rad = cal_ang * kDegToRad;
        double raw_x = dist_m * std::cos(rad);
        double raw_y = dist_m * std::sin(rad);
        if (c.flip_x) raw_x = -raw_x;
        if (c.flip_y) raw_y = -raw_y;

        if (c.enable_continuity_filter && has_last_dist) {
            if (std::fabs(dist_m - last_valid_dist_m) > c.max_distance_jump_m) {
                stats.rejected_continuity++;
                return;
            }
        }
        last_valid_dist_m = dist_m;
        has_last_dist = true;

        // Tier 3: Mount Transform
        double sx = raw_x * c.r00 + raw_y * c.r01 + c.mount_x;
        double sy = raw_x * c.r10 + raw_y * c.r11 + c.mount_y;
        double sz = raw_x * c.r20 + raw_y * c.r21 + c.mount_z;

        // Static Background Check (in Polar Space)
        uint8_t is_bg = 0;
        if (bg_calibrated_ && bg_num_bins_ > 0 && dist_m > 0.05) {
            int idx = static_cast<int>(std::floor(cal_ang / bg_bin_res_deg_)) % bg_num_bins_;
            if (idx < 0) idx += bg_num_bins_;
            if (bg_medians_[idx] > 0.05f && bg_hits_[idx] >= 3) {
                double eff_tol = std::max(bg_default_tol_m_, static_cast<double>(bg_stds_[idx]) * 2.5);
                if (std::fabs(dist_m - bg_medians_[idx]) <= eff_tol) {
                    is_bg = 1;
                }
            }
        }
        if (is_bg) {
            stats.rejected_background++;
            if (c.drop_background && !c.is_calibrating) {
                return;
            }
        }

        // Interaction Zone Check
        bool in_zone = false;
        if (c.zone_shape == 0) {
            in_zone = (sx >= min_zx && sx <= max_zx && sy >= min_zy && sy <= max_zy);
        } else {
            double dx = sx - c.circle_cx;
            double dy = sy - c.circle_cy;
            in_zone = ((dx * dx + dy * dy) <= circle_r_sq);
        }
        if (!in_zone) {
            stats.rejected_outside_zone++;
        }

        // Tier 4: Homography + LUT Warps
        double u = 0.5, v = 0.5, pre_u = 0.5, pre_v = 0.5;
        project_stage_to_norm_locked(sx, sy, c, min_zx, max_zy, zone_w, zone_h,
                                     cal_off_x_norm, cal_off_y_norm, u, v, pre_u, pre_v);

        if (in_zone && !is_bg) {
            stats.valid_count++;
        }

        NativeStagePoint sp{};
        sp.raw_x = static_cast<float>(raw_x);
        sp.raw_y = static_cast<float>(raw_y);
        sp.stage_x = static_cast<float>(sx);
        sp.stage_y = static_cast<float>(sy);
        sp.stage_z = static_cast<float>(sz);
        sp.norm_x = static_cast<float>(u);
        sp.norm_y = static_cast<float>(v);
        sp.pre_manual_norm_x = static_cast<float>(pre_u);
        sp.pre_manual_norm_y = static_cast<float>(pre_v);
        sp.mm_x = static_cast<float>(u * c.disp_w_mm);
        sp.mm_y = static_cast<float>(v * c.disp_h_mm);
        sp.pixel_x = static_cast<int32_t>(std::llround(u * std::max(1, c.res_w - 1)));
        sp.pixel_y = static_cast<int32_t>(std::llround(v * std::max(1, c.res_h - 1)));
        sp.angle_deg = pt.angle_deg;
        sp.cal_angle_deg = static_cast<float>(cal_ang);
        sp.distance_m = static_cast<float>(dist_m);
        sp.intensity = pt.intensity;
        sp.inside_zone = in_zone ? 1 : 0;
        sp.is_background = is_bg;
        sp.timestamp_ns = pt.timestamp_ns;
        out_pts.push_back(sp);
    }

    void project_stage_to_norm_locked(double sx, double sy, const NativeEngineConfig& c,
                                      double min_zx, double max_zy, double zone_w, double zone_h,
                                      double cal_off_x_norm, double cal_off_y_norm,
                                      double& out_u, double& out_v,
                                      double& out_pre_u, double& out_pre_v) const {
        double u = 0.5, v = 0.5;
        double pre_u = 0.5, pre_v = 0.5;
        bool use_homog = (c.has_homography != 0) && (c.is_calibrating == 0);

        if (use_homog) {
            double w = c.h[6] * sx + c.h[7] * sy + c.h[8];
            if (w > 1e-7) {
                u = (c.h[0] * sx + c.h[1] * sy + c.h[2]) / w;
                v = (c.h[3] * sx + c.h[4] * sy + c.h[5]) / w;
                if (c.has_local_warp_lut && local_warp_lut_.enabled) {
                    double du = 0.0, dv = 0.0;
                    local_warp_lut_.sample(u, v, du, dv);
                    u += du; v += dv;
                }
                pre_u = u; pre_v = v;
                if (c.has_manual_grid_lut && manual_grid_lut_.enabled) {
                    double du = 0.0, dv = 0.0;
                    manual_grid_lut_.sample(u, v, du, dv);
                    u += du; v += dv;
                }
                u += cal_off_x_norm;
                v += cal_off_y_norm;
                out_u = std::clamp(u, 0.0, 1.0);
                out_v = std::clamp(v, 0.0, 1.0);
                out_pre_u = std::clamp(pre_u, -0.25, 1.25);
                out_pre_v = std::clamp(pre_v, -0.25, 1.25);
                return;
            }
            out_u = 0.5; out_v = 0.5;
            out_pre_u = 0.5; out_pre_v = 0.5;
            return;
        }

        if (c.zone_shape == 0) {
            u = (sx - min_zx) / zone_w;
            v = (max_zy - sy) / zone_h;
        } else {
            double r = std::max(0.001, static_cast<double>(c.circle_r));
            u = (sx - (c.circle_cx - r)) / zone_w;
            v = (c.circle_cy + r - sy) / zone_h;
        }
        pre_u = u; pre_v = v;
        if (!c.is_calibrating && c.has_manual_grid_lut && manual_grid_lut_.enabled) {
            double du = 0.0, dv = 0.0;
            manual_grid_lut_.sample(u, v, du, dv);
            u += du; v += dv;
        }
        u += cal_off_x_norm;
        v += cal_off_y_norm;
        out_u = std::clamp(u, 0.0, 1.0);
        out_v = std::clamp(v, 0.0, 1.0);
        out_pre_u = std::clamp(pre_u, -0.25, 1.25);
        out_pre_v = std::clamp(pre_v, -0.25, 1.25);
    }

    void filter_and_project_points(const NativeRawPoint* raw_pts, int32_t count, const NativeEngineConfig& c,
                                   std::vector<NativeStagePoint>& out_pts, NativeFilterStats& stats,
                                   uint64_t fallback_ts_ns) const {
        double min_zx = std::min(c.rect_min_x, c.rect_max_x);
        double max_zx = std::max(c.rect_min_x, c.rect_max_x);
        double min_zy = std::min(c.rect_min_y, c.rect_max_y);
        double max_zy = std::max(c.rect_min_y, c.rect_max_y);
        double circle_r = std::max(0.001, static_cast<double>(c.circle_r));
        double circle_r_sq = circle_r * circle_r;
        double zone_w = (c.zone_shape == 0) ? std::max(0.001, max_zx - min_zx) : (2.0 * circle_r);
        double zone_h = (c.zone_shape == 0) ? std::max(0.001, max_zy - min_zy) : (2.0 * circle_r);
        double cal_off_x = static_cast<double>(c.cal_offset_x_mm) / std::max(1.0f, c.disp_w_mm);
        double cal_off_y = static_cast<double>(c.cal_offset_y_mm) / std::max(1.0f, c.disp_h_mm);

        double last_valid_dist = 0.0;
        bool has_last_dist = false;
        out_pts.reserve(std::min<int32_t>(count, kMaxFramePoints));

        for (int32_t i = 0; i < count; ++i) {
            NativeRawPoint p = raw_pts[i];
            if (p.timestamp_ns == 0) p.timestamp_ns = fallback_ts_ns;
            project_single_point(p, c, min_zx, max_zx, min_zy, max_zy, circle_r_sq,
                                 zone_w, zone_h, cal_off_x, cal_off_y,
                                 last_valid_dist, has_last_dist, stats, out_pts);
        }
    }

    // ========================================================================
    // Live Streaming Packet Ingestion (Full-Frame OR Sub-Frame Sector Flush!)
    // ========================================================================
    void ingest_decoded_packet(const NativeRawPoint* pts, int count, float /*speed_hz*/, uint64_t arrival_ns,
                               const NativeEngineConfig& c) {

        if (c.streaming_sector_mode == 0 || c.is_calibrating) {
            // Full 360 revolution mode
            for (int i = 0; i < count; ++i) {
                if (pts[i].angle_deg < 20.0f && rev_last_angle_ > 340.0) {
                    if (rev_accum_pts_.size() >= 100) {
                        completed_scans_.fetch_add(1, std::memory_order_relaxed);
                        process_stream_batch(rev_accum_pts_.data(), static_cast<int32_t>(rev_accum_pts_.size()),
                                             c, false, 0.0, 360.0, arrival_ns);
                    }
                    rev_accum_pts_.clear();
                }
                if (rev_accum_pts_.size() < kMaxFramePoints) {
                    rev_accum_pts_.push_back(pts[i]);
                }
                rev_last_angle_ = pts[i].angle_deg;
            }
            if (rev_accum_pts_.size() > 1400) {
                completed_scans_.fetch_add(1, std::memory_order_relaxed);
                process_stream_batch(rev_accum_pts_.data(), static_cast<int32_t>(rev_accum_pts_.size()),
                                     c, false, 0.0, 360.0, arrival_ns);
                rev_accum_pts_.clear();
            }
            return;
        }

        // STREAMING SECTOR MODE: Low-latency sub-revolution flush without splitting hands!
        double min_zx = std::min(c.rect_min_x, c.rect_max_x);
        double max_zx = std::max(c.rect_min_x, c.rect_max_x);
        double min_zy = std::min(c.rect_min_y, c.rect_max_y);
        double max_zy = std::max(c.rect_min_y, c.rect_max_y);
        double circle_r = std::max(0.001, static_cast<double>(c.circle_r));
        double circle_r_sq = circle_r * circle_r;
        double zone_w = (c.zone_shape == 0) ? std::max(0.001, max_zx - min_zx) : (2.0 * circle_r);
        double zone_h = (c.zone_shape == 0) ? std::max(0.001, max_zy - min_zy) : (2.0 * circle_r);
        double cal_off_x = static_cast<double>(c.cal_offset_x_mm) / std::max(1.0f, c.disp_w_mm);
        double cal_off_y = static_cast<double>(c.cal_offset_y_mm) / std::max(1.0f, c.disp_h_mm);

        for (int i = 0; i < count; ++i) {
            double ang = pts[i].angle_deg;
            // Track 360 wrap for completed_scans counter & UI snapshot ring
            if (ang < 20.0 && rev_last_angle_ > 340.0) {
                completed_scans_.fetch_add(1, std::memory_order_relaxed);
                // Publish accumulated UI visualization frame
                {
                    std::lock_guard<std::mutex> lk(state_mtx_);
                    latest_snapshot_pts_.swap(ui_rev_stage_pts_);
                    ui_rev_stage_pts_.clear();
                    last_filter_stats_ = ui_rev_stats_;
                }
                ui_rev_stats_ = NativeFilterStats{};
            }
            rev_last_angle_ = ang;

            ui_rev_stats_.raw_count++;
            double last_d = last_cont_dist_m_;
            bool has_ld = has_last_cont_dist_;

            size_t before_sz = ui_rev_stage_pts_.size();
            project_single_point(pts[i], c, min_zx, max_zx, min_zy, max_zy, circle_r_sq,
                                 zone_w, zone_h, cal_off_x, cal_off_y,
                                 last_d, has_ld, ui_rev_stats_, ui_rev_stage_pts_);
            last_cont_dist_m_ = last_d;
            has_last_cont_dist_ = has_ld;

            if (ui_rev_stage_pts_.size() > before_sz) {
                const NativeStagePoint& sp = ui_rev_stage_pts_.back();
                if (sp.inside_zone && !sp.is_background) {
                    if (sector_accum_pts_.size() < 1024) {
                        sector_accum_pts_.push_back(sp);
                    }
                    last_fg_angle_ = ang;
                    last_fg_dist_m_ = sp.distance_m;
                    has_pending_fg_ = true;
                }
            }

            if (!sector_started_) {
                sector_started_ = true;
                sector_start_deg_ = ang;
                sector_last_deg_ = ang;
                sector_span_deg_ = 0.0;
            } else {
                double step_deg = angle_diff_cw(sector_last_deg_, ang);
                if (step_deg < 60.0) sector_span_deg_ += step_deg;
                sector_last_deg_ = ang;
            }

            // Decide if safe to flush current sector!
            double target_sector = std::clamp(static_cast<double>(c.sector_flush_deg), 12.0, 90.0);
            bool force_max_span = (sector_span_deg_ >= 75.0);
            bool reached_target = (sector_span_deg_ >= target_sector);
            bool exited_zone_roi = (has_zone_arc_ && !angle_in_arc_cw(ang, zone_arc_start_deg_, zone_arc_end_deg_, 0.0) && has_pending_fg_);

            bool safe_cluster_gap = true;
            if (has_pending_fg_) {
                double gap_deg = angle_diff_cw(last_fg_angle_, ang);
                double need_gap_rad = std::atan2(static_cast<double>(c.hand_merge_distance_m) * 1.1,
                                                 std::max(0.25, last_fg_dist_m_));
                double need_gap_deg = std::clamp(need_gap_rad * kRadToDeg, 3.0, 22.0);
                safe_cluster_gap = (gap_deg >= need_gap_deg);
            }

            if (force_max_span || exited_zone_roi || (reached_target && safe_cluster_gap)) {
                uint64_t t_proc0 = qpc_now_ns();
                cluster_points(sector_accum_pts_, c, scratch_clusters_, arrival_ns);
                scratch_events_.clear();
                bool any_active_or_event = false;
                {
                    std::lock_guard<std::mutex> lk(state_mtx_);
                    update_tracker_locked(scratch_clusters_, c, true, sector_start_deg_, ang, arrival_ns, scratch_events_);
                    last_cluster_count_ = static_cast<uint32_t>(scratch_clusters_.size());
                    last_point_count_ = static_cast<uint32_t>(ui_rev_stage_pts_.size());
                    for (const auto& ev : scratch_events_) {
                        if (pending_events_.size() < kMaxEventsPerStep) pending_events_.push_back(ev);
                    }
                    any_active_or_event = (!scratch_clusters_.empty() || !scratch_events_.empty());
                }
                uint64_t t_proc1 = qpc_now_ns();
                sector_flushes_.fetch_add(1, std::memory_order_relaxed);
                record_timing_sample(static_cast<float>((t_proc1 - t_proc0) * 1e-3), arrival_ns);
                last_flush_arrival_ns_.store(arrival_ns, std::memory_order_release);
                if (any_active_or_event && fresh_udp_event_) {
                    // Immediate zero-wait wakeup of UDP sender thread on real hand detection!
                    SetEvent(fresh_udp_event_);
                }
                sector_accum_pts_.clear();
                has_pending_fg_ = false;
                sector_start_deg_ = ang;
                sector_span_deg_ = 0.0;
            }
        }
    }

    void process_stream_batch(const NativeRawPoint* pts, int32_t count, const NativeEngineConfig& c,
                              bool sector_mode, double arc_a, double arc_b, uint64_t arrival_ns) {
        uint64_t t0 = qpc_now_ns();
        active_stage_pts_.clear();
        NativeFilterStats stats{};
        stats.raw_count = static_cast<uint32_t>(count);
        filter_and_project_points(pts, count, c, active_stage_pts_, stats, arrival_ns);
        cluster_points(active_stage_pts_, c, scratch_clusters_, arrival_ns);
        scratch_events_.clear();
        {
            std::lock_guard<std::mutex> lk(state_mtx_);
            update_tracker_locked(scratch_clusters_, c, sector_mode, arc_a, arc_b, arrival_ns, scratch_events_);
            latest_snapshot_pts_ = active_stage_pts_;
            last_filter_stats_ = stats;
            last_cluster_count_ = static_cast<uint32_t>(scratch_clusters_.size());
            last_point_count_ = static_cast<uint32_t>(active_stage_pts_.size());
            for (const auto& ev : scratch_events_) {
                if (pending_events_.size() < kMaxEventsPerStep) pending_events_.push_back(ev);
            }
        }
        uint64_t t1 = qpc_now_ns();
        record_timing_sample(static_cast<float>((t1 - t0) * 1e-3), arrival_ns);
        last_flush_arrival_ns_.store(arrival_ns, std::memory_order_release);
        if (fresh_udp_event_) SetEvent(fresh_udp_event_);
    }

    // ========================================================================
    // Large-LED-Wall Range-Adaptive Spatial Hash + ABD Clustering
    // ========================================================================
    void cluster_points(const std::vector<NativeStagePoint>& stage_pts, const NativeEngineConfig& c,
                        std::vector<InternalCluster>& out_clusters, uint64_t fallback_ns) {
        out_clusters.clear();
        std::vector<int> fg_idx;
        fg_idx.reserve(stage_pts.size());
        for (int i = 0; i < static_cast<int>(stage_pts.size()); ++i) {
            if (stage_pts[i].inside_zone && !stage_pts[i].is_background) {
                fg_idx.push_back(i);
            }
        }
        const int n = static_cast<int>(fg_idx.size());
        if (n == 0) return;

        // Per-point adaptive link radius (handles 0.5m close range AND 12m+ huge LED wall corners!)
        std::vector<double> link_r(n);
        double max_cell = 0.05;
        double base_dist = (c.clustering_mode == 1) ? c.dbscan_epsilon_m : c.cluster_distance_m;
        base_dist = std::max(0.01, base_dist);
        double dtheta = 0.0135; // ~0.77 deg nominal angular step (460-500 pts/rev)
        double lam_rad = std::clamp(static_cast<double>(c.abd_lambda_deg), 3.0, 45.0) * kDegToRad;
        double sin_ratio = std::sin(dtheta) / std::max(0.02, std::sin(std::max(0.02, lam_rad - dtheta)));
        double abd_bias = 3.0 * std::max(0.002, static_cast<double>(c.abd_sigma_r_m));
        double max_abd = std::max(base_dist, static_cast<double>(c.abd_max_gap_m));

        for (int i = 0; i < n; ++i) {
            const NativeStagePoint& sp = stage_pts[fg_idx[i]];
            double r = std::max(0.15, static_cast<double>(sp.distance_m));
            double lr = base_dist;
            if (c.adaptive_clustering || c.clustering_mode == 0) {
                double abd = r * sin_ratio + abd_bias;
                lr = std::clamp(std::max(base_dist, abd), base_dist, max_abd);
            }
            link_r[i] = lr;
            if (lr > max_cell) max_cell = lr;
        }
        double cell_size = std::max(0.05, max_cell);

        // Build O(N) spatial hash grid using open addressing / vector buckets
        struct CellEntry { int gx, gy; int head; };
        constexpr int kHashCap = 2048;
        std::vector<int> bucket_head(kHashCap, -1);
        std::vector<CellEntry> cells;
        cells.reserve(n);
        std::vector<int> pt_next(n, -1);

        auto hash_cell = [](int gx, int gy) -> int {
            uint32_t h = static_cast<uint32_t>(gx * 73856093) ^ static_cast<uint32_t>(gy * 19349663);
            return static_cast<int>(h & (kHashCap - 1));
        };

        auto find_or_insert_cell = [&](int gx, int gy) -> int {
            int b = hash_cell(gx, gy);
            for (int c_idx = bucket_head[b]; c_idx != -1; ) {
                if (cells[c_idx].gx == gx && cells[c_idx].gy == gy) return c_idx;
                // Linear chain via cells is avoided by scanning or storing next in separate vec
                break;
            }
            return -1;
        };
        (void)find_or_insert_cell;

        std::vector<int> cell_next;
        cell_next.reserve(n);

        for (int i = 0; i < n; ++i) {
            const NativeStagePoint& sp = stage_pts[fg_idx[i]];
            int gx = static_cast<int>(std::floor(sp.stage_x / cell_size));
            int gy = static_cast<int>(std::floor(sp.stage_y / cell_size));
            int b = hash_cell(gx, gy);
            int found = -1;
            for (int ci = bucket_head[b]; ci != -1; ci = cell_next[ci]) {
                if (cells[ci].gx == gx && cells[ci].gy == gy) {
                    found = ci;
                    break;
                }
            }
            if (found == -1) {
                found = static_cast<int>(cells.size());
                cells.push_back({gx, gy, -1});
                cell_next.push_back(bucket_head[b]);
                bucket_head[b] = found;
            }
            pt_next[i] = cells[found].head;
            cells[found].head = i;
        }

        auto get_cell_head = [&](int gx, int gy) -> int {
            int b = hash_cell(gx, gy);
            for (int ci = bucket_head[b]; ci != -1; ci = cell_next[ci]) {
                if (cells[ci].gx == gx && cells[ci].gy == gy) return cells[ci].head;
            }
            return -1;
        };

        // Connected components / DBSCAN
        std::vector<uint8_t> visited(n, 0);
        std::vector<std::vector<int>> sub_clusters;
        std::vector<int> queue;
        queue.reserve(64);
        std::vector<int> neigh;
        neigh.reserve(32);

        bool use_dbscan = (c.clustering_mode == 1);
        int min_samples = std::max(1, c.dbscan_min_samples);

        for (int i = 0; i < n; ++i) {
            if (visited[i]) continue;
            visited[i] = 1;

            if (use_dbscan) {
                // Count neighbors of i
                neigh.clear();
                const NativeStagePoint& pi = stage_pts[fg_idx[i]];
                int cgx = static_cast<int>(std::floor(pi.stage_x / cell_size));
                int cgy = static_cast<int>(std::floor(pi.stage_y / cell_size));
                for (int dx = -1; dx <= 1; ++dx) {
                    for (int dy = -1; dy <= 1; ++dy) {
                        for (int j = get_cell_head(cgx + dx, cgy + dy); j != -1; j = pt_next[j]) {
                            const NativeStagePoint& pj = stage_pts[fg_idx[j]];
                            double ddx = pi.stage_x - pj.stage_x;
                            double ddy = pi.stage_y - pj.stage_y;
                            double thresh = std::max(link_r[i], link_r[j]);
                            if (ddx * ddx + ddy * ddy <= thresh * thresh) {
                                neigh.push_back(j);
                            }
                        }
                    }
                }
                int eff_min_samp = (pi.distance_m > 2.5f && c.adaptive_clustering) ? std::min(min_samples, 2) : min_samples;
                if (static_cast<int>(neigh.size()) < eff_min_samp) continue;

                std::vector<int> comp;
                comp.push_back(i);
                queue.assign(neigh.begin(), neigh.end());
                std::vector<uint8_t> in_comp(n, 0);
                in_comp[i] = 1;
                for (int qidx : queue) in_comp[qidx] = 1;

                size_t qh = 0;
                while (qh < queue.size()) {
                    int curr = queue[qh++];
                    if (curr != i) comp.push_back(curr);
                    if (!visited[curr]) {
                        visited[curr] = 1;
                        neigh.clear();
                        const NativeStagePoint& pc = stage_pts[fg_idx[curr]];
                        int gxc = static_cast<int>(std::floor(pc.stage_x / cell_size));
                        int gyc = static_cast<int>(std::floor(pc.stage_y / cell_size));
                        for (int dx = -1; dx <= 1; ++dx) {
                            for (int dy = -1; dy <= 1; ++dy) {
                                for (int j = get_cell_head(gxc + dx, gyc + dy); j != -1; j = pt_next[j]) {
                                    const NativeStagePoint& pj = stage_pts[fg_idx[j]];
                                    double ddx = pc.stage_x - pj.stage_x;
                                    double ddy = pc.stage_y - pj.stage_y;
                                    double thresh = std::max(link_r[curr], link_r[j]);
                                    if (ddx * ddx + ddy * ddy <= thresh * thresh) neigh.push_back(j);
                                }
                            }
                        }
                        if (static_cast<int>(neigh.size()) >= eff_min_samp) {
                            for (int nxt : neigh) {
                                if (!in_comp[nxt]) {
                                    in_comp[nxt] = 1;
                                    queue.push_back(nxt);
                                }
                            }
                        }
                    }
                }
                sub_clusters.push_back(std::move(comp));
            } else {
                // Fast BFS / ABD connected components
                std::vector<int> comp;
                queue.clear();
                queue.push_back(i);
                size_t qh = 0;
                while (qh < queue.size()) {
                    int curr = queue[qh++];
                    comp.push_back(curr);
                    const NativeStagePoint& pc = stage_pts[fg_idx[curr]];
                    int gxc = static_cast<int>(std::floor(pc.stage_x / cell_size));
                    int gyc = static_cast<int>(std::floor(pc.stage_y / cell_size));
                    for (int dx = -1; dx <= 1; ++dx) {
                        for (int dy = -1; dy <= 1; ++dy) {
                            for (int j = get_cell_head(gxc + dx, gyc + dy); j != -1; j = pt_next[j]) {
                                if (visited[j]) continue;
                                const NativeStagePoint& pj = stage_pts[fg_idx[j]];
                                double ddx = pc.stage_x - pj.stage_x;
                                double ddy = pc.stage_y - pj.stage_y;
                                double thresh = std::max(link_r[curr], link_r[j]);
                                if (ddx * ddx + ddy * ddy <= thresh * thresh) {
                                    visited[j] = 1;
                                    queue.push_back(j);
                                }
                            }
                        }
                    }
                }
                sub_clusters.push_back(std::move(comp));
            }
        }

        // Sub-cluster merge for open palms / split fingers (strictly bounded by max_hand_spread_m)
        int num_sc = static_cast<int>(sub_clusters.size());
        std::vector<std::vector<int>> merged;
        double merge_d = c.hand_merge_distance_m;
        double max_spread = std::max(0.08f, c.max_hand_spread_m);

        if (num_sc > 1 && merge_d > 0.0) {
            struct ScBounds { double cx, cy, minx, maxx, miny, maxy; };
            std::vector<ScBounds> bnd(num_sc);
            for (int i = 0; i < num_sc; ++i) {
                double sx = 0, sy = 0, minx = 1e9, maxx = -1e9, miny = 1e9, maxy = -1e9;
                for (int idx : sub_clusters[i]) {
                    const NativeStagePoint& p = stage_pts[fg_idx[idx]];
                    sx += p.stage_x; sy += p.stage_y;
                    minx = std::min(minx, static_cast<double>(p.stage_x));
                    maxx = std::max(maxx, static_cast<double>(p.stage_x));
                    miny = std::min(miny, static_cast<double>(p.stage_y));
                    maxy = std::max(maxy, static_cast<double>(p.stage_y));
                }
                double inv = 1.0 / sub_clusters[i].size();
                bnd[i] = {sx * inv, sy * inv, minx, maxx, miny, maxy};
            }

            std::vector<std::vector<int>> adj(num_sc);
            double merge_sq = merge_d * merge_d;
            for (int i = 0; i < num_sc; ++i) {
                for (int j = i + 1; j < num_sc; ++j) {
                    double cd = std::hypot(bnd[i].cx - bnd[j].cx, bnd[i].cy - bnd[j].cy);
                    if (cd > merge_d * 1.35) continue;
                    double cminx = std::min(bnd[i].minx, bnd[j].minx);
                    double cmaxx = std::max(bnd[i].maxx, bnd[j].maxx);
                    double cminy = std::min(bnd[i].miny, bnd[j].miny);
                    double cmaxy = std::max(bnd[i].maxy, bnd[j].maxy);
                    if ((cmaxx - cminx) > max_spread * 1.25 || (cmaxy - cminy) > max_spread * 1.25) continue;

                    double min_d_sq = 1e18;
                    for (int ia : sub_clusters[i]) {
                        const NativeStagePoint& pa = stage_pts[fg_idx[ia]];
                        for (int ib : sub_clusters[j]) {
                            const NativeStagePoint& pb = stage_pts[fg_idx[ib]];
                            double d2 = (pa.stage_x - pb.stage_x) * (pa.stage_x - pb.stage_x) +
                                        (pa.stage_y - pb.stage_y) * (pa.stage_y - pb.stage_y);
                            if (d2 < min_d_sq) min_d_sq = d2;
                        }
                    }
                    if (min_d_sq <= merge_sq) {
                        adj[i].push_back(j);
                        adj[j].push_back(i);
                    }
                }
            }
            std::vector<uint8_t> sc_vis(num_sc, 0);
            for (int i = 0; i < num_sc; ++i) {
                if (sc_vis[i]) continue;
                sc_vis[i] = 1;
                std::vector<int> comb;
                std::vector<int> q = {i};
                size_t qh = 0;
                while (qh < q.size()) {
                    int curr = q[qh++];
                    comb.insert(comb.end(), sub_clusters[curr].begin(), sub_clusters[curr].end());
                    for (int nb : adj[curr]) {
                        if (!sc_vis[nb]) {
                            sc_vis[nb] = 1;
                            q.push_back(nb);
                        }
                    }
                }
                merged.push_back(std::move(comb));
            }
        } else {
            merged = std::move(sub_clusters);
        }

        // Convert final clusters to centroids/fingertips
        std::vector<double> xs, ys, nxs, nys, pnxs, pnys, mmxs, mmys;
        double min_zx = std::min(c.rect_min_x, c.rect_max_x);
        double max_zy = std::max(c.rect_min_y, c.rect_max_y);
        double circle_r = std::max(0.001, static_cast<double>(c.circle_r));
        double zone_w = (c.zone_shape == 0) ? std::max(0.001, std::max(c.rect_min_x, c.rect_max_x) - min_zx) : (2.0 * circle_r);
        double zone_h = (c.zone_shape == 0) ? std::max(0.001, max_zy - std::min(c.rect_min_y, c.rect_max_y)) : (2.0 * circle_r);
        double cal_off_x = static_cast<double>(c.cal_offset_x_mm) / std::max(1.0f, c.disp_w_mm);
        double cal_off_y = static_cast<double>(c.cal_offset_y_mm) / std::max(1.0f, c.disp_h_mm);

        for (const auto& cl : merged) {
            const int cn = static_cast<int>(cl.size());
            if (cn == 0) continue;

            // Compute mean distance from sensor for far-wall adaptive minimum points
            double avg_dist = 0.0;
            uint64_t ts_sum = 0;
            for (int idx : cl) {
                avg_dist += stage_pts[fg_idx[idx]].distance_m;
                ts_sum += (stage_pts[fg_idx[idx]].timestamp_ns ? stage_pts[fg_idx[idx]].timestamp_ns : fallback_ns) / 1000ULL;
            }
            avg_dist /= cn;
            uint64_t avg_ts_ns = (ts_sum / cn) * 1000ULL;

            int eff_min_pts = std::max(1, c.min_cluster_points);
            if (c.far_single_point_enabled && avg_dist >= 3.5) {
                eff_min_pts = 1;
            } else if (c.adaptive_clustering && avg_dist >= 2.5) {
                eff_min_pts = std::min(eff_min_pts, 2);
            }
            if (cn < eff_min_pts) continue;

            xs.resize(cn); ys.resize(cn);
            nxs.resize(cn); nys.resize(cn);
            pnxs.resize(cn); pnys.resize(cn);
            mmxs.resize(cn); mmys.resize(cn);

            double sum_w = 0.0;
            double wx_iw = 0.0, wy_iw = 0.0;
            for (int k = 0; k < cn; ++k) {
                const NativeStagePoint& sp = stage_pts[fg_idx[cl[k]]];
                xs[k] = sp.stage_x; ys[k] = sp.stage_y;
                nxs[k] = sp.norm_x; nys[k] = sp.norm_y;
                pnxs[k] = sp.pre_manual_norm_x; pnys[k] = sp.pre_manual_norm_y;
                mmxs[k] = sp.mm_x; mmys[k] = sp.mm_y;
                double w = std::max(1.0, static_cast<double>(sp.intensity));
                wx_iw += xs[k] * w; wy_iw += ys[k] * w; sum_w += w;
            }

            auto median_of = [](std::vector<double>& v) -> double {
                size_t m = v.size() / 2;
                std::nth_element(v.begin(), v.begin() + m, v.end());
                double hi = v[m];
                if (v.size() % 2 == 1) return hi;
                std::nth_element(v.begin(), v.begin() + (m - 1), v.end());
                return 0.5 * (v[m - 1] + hi);
            };

            double wx, wy;
            if (c.intensity_weighting && sum_w > 0.0) {
                wx = wx_iw / sum_w;
                wy = wy_iw / sum_w;
            } else if (c.use_trimmed_mean && cn >= 5) {
                std::sort(xs.begin(), xs.end());
                std::sort(ys.begin(), ys.end());
                int tk = std::max(1, static_cast<int>(0.10 * cn));
                double sx = 0, sy = 0;
                for (int k = tk; k < cn - tk; ++k) { sx += xs[k]; sy += ys[k]; }
                int cnt_t = std::max(1, cn - 2 * tk);
                wx = sx / cnt_t; wy = sy / cnt_t;
            } else {
                wx = median_of(xs);
                wy = median_of(ys);
            }

            double max_r = 0.0;
            double var_r = 0.0;
            for (int k = 0; k < cn; ++k) {
                const NativeStagePoint& sp = stage_pts[fg_idx[cl[k]]];
                double d = std::hypot(sp.stage_x - wx, sp.stage_y - wy);
                if (d > max_r) max_r = d;
                var_r += d * d;
            }
            if (max_r > c.max_cluster_radius_m) continue;

            double cx = wx, cy = wy;
            double cnx, cny, cmx, cmy;
            double pnx = median_of(pnxs);
            double pny = median_of(pnys);

            if (c.touch_anchor_mode == 2) { // LEADING_EDGE
                double best_edge = 1e9;
                int best_k = 0;
                for (int k = 0; k < cn; ++k) {
                    const NativeStagePoint& sp = stage_pts[fg_idx[cl[k]]];
                    double edge_d = std::min({static_cast<double>(sp.norm_x), 1.0 - sp.norm_x,
                                              static_cast<double>(sp.norm_y), 1.0 - sp.norm_y});
                    if (edge_d < best_edge) { best_edge = edge_d; best_k = k; }
                }
                const NativeStagePoint& ep = stage_pts[fg_idx[cl[best_k]]];
                cx = ep.stage_x; cy = ep.stage_y;
                cnx = ep.norm_x; cny = ep.norm_y;
                cmx = ep.mm_x; cmy = ep.mm_y;
            } else {
                if (c.touch_anchor_mode == 1 && cn > 3) { // FINGERTIP (closest to wall/sensor front or narrowest extremity)
                    // Project along primary axis, pick narrower extremity
                    double mx = 0, my = 0;
                    for (int k = 0; k < cn; ++k) {
                        const NativeStagePoint& sp = stage_pts[fg_idx[cl[k]]];
                        mx += sp.stage_x; my += sp.stage_y;
                    }
                    mx /= cn; my /= cn;
                    double sxx = 0, sxy = 0, syy = 0;
                    for (int k = 0; k < cn; ++k) {
                        const NativeStagePoint& sp = stage_pts[fg_idx[cl[k]]];
                        double dx = sp.stage_x - mx, dy = sp.stage_y - my;
                        sxx += dx * dx; sxy += dx * dy; syy += dy * dy;
                    }
                    double theta = 0.5 * std::atan2(2.0 * sxy, sxx - syy);
                    double ax = std::cos(theta), ay = std::sin(theta);
                    double min_p = 1e9, max_p = -1e9;
                    for (int k = 0; k < cn; ++k) {
                        const NativeStagePoint& sp = stage_pts[fg_idx[cl[k]]];
                        double pr = (sp.stage_x - mx) * ax + (sp.stage_y - my) * ay;
                        min_p = std::min(min_p, pr);
                        max_p = std::max(max_p, pr);
                    }
                    if ((max_p - min_p) > 0.04) {
                        // Compute orthogonal spread at both ends
                        double sum_o1 = 0, sum_o2 = 0, cnt1 = 0, cnt2 = 0;
                        double p75 = min_p + 0.75 * (max_p - min_p);
                        double p25 = min_p + 0.25 * (max_p - min_p);
                        for (int k = 0; k < cn; ++k) {
                            const NativeStagePoint& sp = stage_pts[fg_idx[cl[k]]];
                            double dx = sp.stage_x - mx, dy = sp.stage_y - my;
                            double pr = dx * ax + dy * ay;
                            double ort = -dx * ay + dy * ax;
                            if (pr >= p75) { sum_o1 += ort * ort; cnt1++; }
                            if (pr <= p25) { sum_o2 += ort * ort; cnt2++; }
                        }
                        double sp1 = (cnt1 > 1) ? (sum_o1 / cnt1) : 1e9;
                        double sp2 = (cnt2 > 1) ? (sum_o2 / cnt2) : 1e9;
                        std::vector<double> txv, tyv;
                        for (int k = 0; k < cn; ++k) {
                            const NativeStagePoint& sp = stage_pts[fg_idx[cl[k]]];
                            double pr = (sp.stage_x - mx) * ax + (sp.stage_y - my) * ay;
                            if ((sp1 <= sp2 && pr >= max_p - 0.025) || (sp2 < sp1 && pr <= min_p + 0.025)) {
                                txv.push_back(sp.stage_x); tyv.push_back(sp.stage_y);
                            }
                        }
                        if (!txv.empty()) {
                            cx = median_of(txv);
                            cy = median_of(tyv);
                        }
                    }
                }
                // Project clean centroid through exact Tier 4 Homography + LUT
                double dummy_pu, dummy_pv;
                project_stage_to_norm_locked(cx, cy, c, min_zx, max_zy, zone_w, zone_h,
                                             cal_off_x, cal_off_y, cnx, cny, dummy_pu, dummy_pv);
                cmx = cnx * c.disp_w_mm;
                cmy = cny * c.disp_h_mm;
            }

            double spread = (cn > 2) ? std::sqrt(var_r / cn) : 0.01;
            double base_conf = std::min(1.0, std::max(0.25, cn / 4.0));
            double spread_ratio = std::min(1.0, max_r / std::max(0.05f, c.max_cluster_radius_m));
            double conf = std::clamp(base_conf * (1.1 - 0.5 * spread_ratio), 0.1, 1.0);

            // Sensor-relative raw angle for sector gating
            double ang_from_sensor = wrap_deg_360(std::atan2(cy - c.mount_y, cx - c.mount_x) * kRadToDeg);

            InternalCluster ic{};
            ic.x = cx; ic.y = cy;
            ic.norm_x = cnx; ic.norm_y = cny;
            ic.pre_manual_norm_x = pnx; ic.pre_manual_norm_y = pny;
            ic.mm_x = cmx; ic.mm_y = cmy;
            ic.radius = std::max(0.04, max_r);
            ic.confidence = conf;
            ic.spread = spread;
            ic.angle_deg = ang_from_sensor;
            ic.distance_m = avg_dist;
            ic.point_count = static_cast<uint32_t>(cn);
            ic.hit_time_ns = avg_ts_ns;
            out_clusters.push_back(ic);
        }
    }

    // ========================================================================
    // Fast-Hand Tracker Update (Supports Both Sector Mode & Full-Frame Mode)
    // ========================================================================
    void update_tracker_locked(const std::vector<InternalCluster>& clusters, const NativeEngineConfig& c,
                               bool sector_mode, double sector_raw_start, double sector_raw_end,
                               uint64_t now_ns, std::vector<NativeEventSnapshot>& out_events) {
        double now_wall = unix_now_sec();
        const int n_tracks = static_cast<int>(tracks_.size());
        const int n_clusters = static_cast<int>(clusters.size());
        double gate_dist = std::max(0.05, static_cast<double>(c.association_max_dist_m));

        // Convert raw sector window to stage-space sensor-centered polar angle window if sector_mode
        auto raw_to_stage_ang = [&](double raw_ang) -> double {
            double ca = wrap_deg_360(raw_ang + c.angle_offset_deg);
            if (c.ccw_reversed) ca = wrap_deg_360(360.0 - ca);
            double rad = ca * kDegToRad;
            double rx = std::cos(rad), ry = std::sin(rad);
            if (c.flip_x) rx = -rx;
            if (c.flip_y) ry = -ry;
            double sx = rx * c.r00 + ry * c.r01;
            double sy = rx * c.r10 + ry * c.r11;
            return wrap_deg_360(std::atan2(sy, sx) * kRadToDeg);
        };

        double stage_arc_a = 0.0, stage_arc_b = 360.0;
        if (sector_mode) {
            double sa = raw_to_stage_ang(sector_raw_start);
            double sb = raw_to_stage_ang(sector_raw_end);
            // If flipped/CCW reversed, arc order flips! Ensure arc spans the smaller forward delta
            if (angle_diff_cw(sa, sb) <= 180.0) {
                stage_arc_a = sa; stage_arc_b = sb;
            } else {
                stage_arc_a = sb; stage_arc_b = sa;
            }
        }

        // Determine candidate tracks in this sweep
        std::vector<int> cand_track_indices;
        cand_track_indices.reserve(n_tracks);
        if (!sector_mode) {
            for (int i = 0; i < n_tracks; ++i) cand_track_indices.push_back(i);
        } else {
            for (int i = 0; i < n_tracks; ++i) {
                const InternalTrack& t = tracks_[i];
                double dt_since = std::clamp((now_ns - t.last_seen_ns) * 1e-9, 0.001, 0.5);
                double pred_x = t.x + t.vx * dt_since;
                double pred_y = t.y + t.vy * dt_since;
                double pred_ang = wrap_deg_360(std::atan2(pred_y - c.mount_y, pred_x - c.mount_x) * kRadToDeg);
                if (angle_in_arc_cw(pred_ang, stage_arc_a, stage_arc_b, 18.0)) {
                    cand_track_indices.push_back(i);
                }
            }
        }

        std::vector<uint8_t> matched_tracks(n_tracks, 0);
        std::vector<uint8_t> matched_clusters(n_clusters, 0);

        const int n_cand = static_cast<int>(cand_track_indices.size());
        if (n_cand > 0 && n_clusters > 0) {
            std::vector<double> cost_mat(n_cand * n_clusters, 1e6);
            for (int ri = 0; ri < n_cand; ++ri) {
                const InternalTrack& t = tracks_[cand_track_indices[ri]];
                double spd = std::hypot(t.vx, t.vy);

                for (int j = 0; j < n_clusters; ++j) {
                    const InternalCluster& cl = clusters[j];
                    double dt_j = std::clamp((cl.hit_time_ns - t.last_seen_ns) * 1e-9, 0.001, 0.5);
                    double px = t.x + t.vx * dt_j;
                    double py = t.y + t.vy * dt_j;
                    double dist = std::hypot(px - cl.x, py - cl.y);
                    double raw_dist = std::hypot(t.x - cl.x, t.y - cl.y);
                    // Allow matching against either predicted position or current position (covers sudden stop!)
                    double eff_dist = std::min(dist, raw_dist * 1.15);
                    if (eff_dist <= gate_dist) {
                        double cost = eff_dist;
                        if (spd > 0.08 && dt_j > 0.005) {
                            double ivx = std::clamp((cl.x - t.x) / dt_j, -12.0, 12.0);
                            double ivy = std::clamp((cl.y - t.y) / dt_j, -12.0, 12.0);
                            double ispd = std::hypot(ivx, ivy);
                            if (ispd > 0.08) {
                                double cos_al = (t.vx * ivx + t.vy * ivy) / (spd * ispd);
                                if (cos_al < 0.2) cost += (0.2 - cos_al) * 0.12;
                            }
                        }
                        cost_mat[ri * n_clusters + j] = cost;
                    }
                }
            }

            std::vector<std::pair<int, int>> pairs;
            kuhn_munkres_solve(n_cand, n_clusters, cost_mat.data(), n_clusters, pairs);
            for (const auto& pr : pairs) {
                if (cost_mat[pr.first * n_clusters + pr.second] <= gate_dist * 1.5) {
                    int ti = cand_track_indices[pr.first];
                    int ci = pr.second;
                    matched_tracks[ti] = 1;
                    matched_clusters[ci] = 1;
                    apply_cluster_to_track(tracks_[ti], clusters[ci], c, now_ns, now_wall, out_events);
                }
            }
        }

        // Evaluate missed tracks
        double sensor_hz = std::max(5.0, static_cast<double>(last_sensor_hz_.load(std::memory_order_relaxed)));
        double rev_period_s = 1.0 / sensor_hz;

        for (int i = static_cast<int>(tracks_.size()) - 1; i >= 0; --i) {
            if (matched_tracks[i]) continue;
            InternalTrack& t = tracks_[i];
            double since_seen_s = (now_ns - t.last_seen_ns) * 1e-9;

            bool count_miss = false;
            if (!sector_mode) {
                count_miss = true;
            } else {
                // In sector mode, ONLY count a missed sweep if:
                // 1) Beam actually swept well past track's predicted angle AND
                // 2) At least 65% of a revolution elapsed since last seen OR last beam pass
                double pred_ang = wrap_deg_360(std::atan2(t.y - c.mount_y, t.x - c.mount_x) * kRadToDeg);
                double since_pass_s = (now_ns - t.last_beam_pass_ns) * 1e-9;
                if (angle_in_arc_cw(pred_ang, stage_arc_a, stage_arc_b, 4.0) &&
                    since_seen_s > rev_period_s * 0.55 &&
                    since_pass_s > rev_period_s * 0.55) {
                    count_miss = true;
                    t.last_beam_pass_ns = now_ns;
                }
            }

            if (count_miss) {
                t.missed_frames++;
                if (t.missed_frames == 1) {
                    // Keep t.x/t.y anchored at last_seen_ns so fill_track_snapshots_locked
                    // extrapolates cleanly without double-counting dt_step.
                    t.state = 3; // PREDICTED
                } else {
                    t.state = 4; // LOST
                    t.vx *= 0.5;
                    t.vy *= 0.5;
                    t.speed = std::hypot(t.vx, t.vy);
                }
            }

            if (t.missed_frames > static_cast<uint32_t>(c.max_missed_frames) || since_seen_s > c.lost_timeout_sec) {
                if (t.confirm_count >= effective_confirm_req(t.point_count, c)) {
                    emit_event(out_events, 3, t, now_wall); // touch_up
                    emit_event(out_events, 5, t, now_wall); // exit
                }
                tracks_.erase(tracks_.begin() + i);
            }
        }

        // Create new tracks for unmatched clusters
        for (int j = 0; j < n_clusters; ++j) {
            if (matched_clusters[j]) continue;
            if (tracks_.size() >= kMaxTracks) break;
            const InternalCluster& cl = clusters[j];
            InternalTrack nt{};
            nt.id = next_track_id_++;
            nt.logical_id = find_free_logical_id_locked();
            nt.raw_x = cl.x; nt.raw_y = cl.y;
            nt.raw_norm_x = cl.norm_x; nt.raw_norm_y = cl.norm_y;
            nt.x = cl.x; nt.y = cl.y;
            nt.prop_x = cl.x; nt.prop_y = cl.y;
            nt.norm_x = cl.norm_x; nt.norm_y = cl.norm_y;
            nt.pre_manual_norm_x = cl.pre_manual_norm_x;
            nt.pre_manual_norm_y = cl.pre_manual_norm_y;
            nt.pred_x = cl.x; nt.pred_y = cl.y;
            nt.pred_norm_x = cl.norm_x; nt.pred_norm_y = cl.norm_y;
            nt.mm_x = cl.mm_x; nt.mm_y = cl.mm_y;
            nt.point_count = cl.point_count;
            nt.radius_m = cl.radius;
            nt.confidence = cl.confidence;
            nt.confirm_count = 1;
            nt.last_angle_deg = cl.angle_deg;
            nt.created_ns = cl.hit_time_ns;
            nt.last_seen_ns = cl.hit_time_ns;
            nt.last_beam_pass_ns = cl.hit_time_ns;
            nt.last_prop_ns = now_ns;
            nt.last_update_ns = now_ns;

            nt.kalman.init(cl.x, cl.y, 0.0, 0.0);
            nt.euro_x.min_cutoff = c.one_euro_min_cutoff;
            nt.euro_x.beta = c.one_euro_beta;
            nt.euro_x.d_cutoff = c.one_euro_d_cutoff;
            nt.euro_x.update(cl.x, 0.1);
            nt.euro_y.min_cutoff = c.one_euro_min_cutoff;
            nt.euro_y.beta = c.one_euro_beta;
            nt.euro_y.d_cutoff = c.one_euro_d_cutoff;
            nt.euro_y.update(cl.y, 0.1);
            nt.dema_stage.alpha = c.smoothing_factor;
            double dx, dy;
            nt.dema_stage.update(cl.x, cl.y, dx, dy);

            uint32_t req = effective_confirm_req(cl.point_count, c);
            nt.state = (req <= 1) ? 2 : 0; // ACTIVE immediately or NEW

            emit_event(out_events, 4, nt, now_wall); // enter
            if (nt.state == 2) {
                emit_event(out_events, 1, nt, now_wall); // touch_down
            }
            tracks_.push_back(nt);
        }
    }

    static uint32_t effective_confirm_req(uint32_t point_count, const NativeEngineConfig& c) {
        uint32_t base_req = static_cast<uint32_t>(std::max(1, c.confirmation_frames));
        // Confidence-gated instant confirmation: strong >=3-pt cluster confirms in 1 frame (0ms tap lag!)
        if (c.confidence_instant_confirm && point_count >= 3) {
            return 1;
        }
        return base_req;
    }

    uint16_t find_free_logical_id_locked() const {
        for (uint16_t cand = 1; cand < 512; ++cand) {
            bool used = false;
            for (const auto& t : tracks_) {
                if (t.logical_id == cand) { used = true; break; }
            }
            if (!used) return cand;
        }
        return 1;
    }

    void apply_cluster_to_track(InternalTrack& t, const InternalCluster& cl, const NativeEngineConfig& c,
                                uint64_t now_ns, double now_wall, std::vector<NativeEventSnapshot>& out_events) {
        double dt = std::clamp((cl.hit_time_ns - t.last_seen_ns) * 1e-9, 0.004, 0.5);

        // Evaluate current visual propagated position BEFORE updating so we can smoothly blend any correction
        double prev_disp_x = t.x, prev_disp_y = t.y;
        compute_propagated_pos_locked(t, c, now_ns, prev_disp_x, prev_disp_y);

        // 1. Adaptive Deadzone (micro-jitter suppression when resting)
        double tgt_x = cl.x, tgt_y = cl.y;
        if (c.adaptive_deadzone) {
            double dead = c.deadzone_base_m / (1.0 + t.speed * c.deadzone_velocity_scale);
            if (std::hypot(cl.x - t.x, cl.y - t.y) < dead) {
                tgt_x = t.x;
                tgt_y = t.y;
            }
        }

        // 2. Always update Adaptive Kalman so velocity (vx, vy) & uncertainty are rock-solid
        double sigma_m = c.kalman_meas_noise;
        if (c.kalman_adaptive_r) {
            sigma_m = std::clamp(cl.spread, 0.001, 0.050);
        }
        double prev_kvx = t.kalman.x[2];
        double prev_kvy = t.kalman.x[3];
        double prev_raw_x = t.raw_x;
        double prev_raw_y = t.raw_y;
        double kx, ky;
        t.kalman.update(tgt_x, tgt_y, dt, c.kalman_process_noise, c.kalman_fast_process_noise,
                        sigma_m, c.nis_adaptive_q != 0, kx, ky);
        if (t.age_frames >= 1) {
            double dx_raw = cl.x - prev_raw_x;
            double dy_raw = cl.y - prev_raw_y;
            double obs_vx = dx_raw / dt;
            double obs_vy = dy_raw / dt;
            if (t.kalman.x[2] * prev_kvx <= 0.0 && (obs_vx * t.kalman.x[2] <= 0.0 || std::fabs(obs_vx) < 0.10)) {
                t.kalman.x[2] = 0.0;
            }
            if (t.kalman.x[3] * prev_kvy <= 0.0 && (obs_vy * t.kalman.x[3] <= 0.0 || std::fabs(obs_vy) < 0.10)) {
                t.kalman.x[3] = 0.0;
            }
            if (std::hypot(dx_raw, dy_raw) < 0.006) {
                t.kalman.x[2] *= 0.20;
                t.kalman.x[3] *= 0.20;
            }
        }
        t.uncertainty_mm = t.kalman.uncertainty_mm();

        // 3. Position estimation by filter_mode
        double fx = kx, fy = ky;
        if (c.filter_mode == 0) {
            // ADAPTIVE_KALMAN_ONE_EURO: One-Euro on Kalman estimate for stationary jitter floor
            // with zero-lag velocity tracking and NIS-Kalman velocity for propagation.
            t.euro_x.min_cutoff = c.one_euro_min_cutoff;
            t.euro_x.beta = c.one_euro_beta;
            t.euro_x.d_cutoff = c.one_euro_d_cutoff;
            t.euro_y.min_cutoff = c.one_euro_min_cutoff;
            t.euro_y.beta = c.one_euro_beta;
            t.euro_y.d_cutoff = c.one_euro_d_cutoff;
            fx = t.euro_x.update(kx, dt, t.kalman.x[2]);
            fy = t.euro_y.update(ky, dt, t.kalman.x[3]);
            t.vx = t.kalman.x[2];
            t.vy = t.kalman.x[3];
            t.speed = std::hypot(t.vx, t.vy);
        } else if (c.filter_mode == 1) {
            // Pure NIS-Adaptive Kalman
            fx = kx; fy = ky;
            t.vx = t.kalman.x[2];
            t.vy = t.kalman.x[3];
            t.speed = std::hypot(t.vx, t.vy);
        } else if (c.filter_mode == 4) {
            // Pure One-Euro
            t.euro_x.min_cutoff = c.one_euro_min_cutoff;
            t.euro_x.beta = c.one_euro_beta;
            t.euro_x.d_cutoff = c.one_euro_d_cutoff;
            t.euro_y.min_cutoff = c.one_euro_min_cutoff;
            t.euro_y.beta = c.one_euro_beta;
            t.euro_y.d_cutoff = c.one_euro_d_cutoff;
            fx = t.euro_x.update(tgt_x, dt);
            fy = t.euro_y.update(tgt_y, dt);
            t.vx = t.kalman.x[2];
            t.vy = t.kalman.x[3];
            t.speed = std::hypot(t.vx, t.vy);
        } else {
            // DEMA / EMA
            t.dema_stage.alpha = c.smoothing_factor;
            if (c.filter_mode == 2) {
                t.dema_stage.update(tgt_x, tgt_y, fx, fy);
            } else {
                double a = std::clamp(static_cast<double>(c.smoothing_factor), 0.01, 1.0);
                fx = (1.0 - a) * t.x + a * tgt_x;
                fy = (1.0 - a) * t.y + a * tgt_y;
            }
            double ivx = std::clamp((cl.x - t.x) / dt, -10.0, 10.0);
            double ivy = std::clamp((cl.y - t.y) / dt, -10.0, 10.0);
            double a = c.smoothing_factor;
            t.vx = (1.0 - a) * t.vx + a * ivx;
            t.vy = (1.0 - a) * t.vy + a * ivy;
            t.speed = std::hypot(t.vx, t.vy);
        }

        t.x = fx;
        t.y = fy;
        t.raw_x = cl.x;
        t.raw_y = cl.y;
        t.raw_norm_x = cl.norm_x;
        t.raw_norm_y = cl.norm_y;
        t.point_count = cl.point_count;
        t.radius_m = cl.radius;
        t.last_angle_deg = cl.angle_deg;
        t.missed_frames = 0;
        t.age_frames++;
        t.confirm_count++;
        t.dwell_sec += dt;
        t.last_seen_ns = cl.hit_time_ns;
        t.last_beam_pass_ns = cl.hit_time_ns;
        t.confidence = std::min(1.0, 0.4 + 0.15 * t.confirm_count);

        // Smoothly clamp and store blend residual instead of snapping to zero across jump_threshold_m
        if (t.age_frames > 1) {
            double err_x = prev_disp_x - fx;
            double err_y = prev_disp_y - fy;
            double jump = std::hypot(err_x, err_y);
            double max_blend = std::max(0.03, static_cast<double>(c.jump_threshold_m));
            if (jump > max_blend && jump > 1e-9) {
                double sc = max_blend / jump;
                err_x *= sc;
                err_y *= sc;
            }
            t.blend_err_0_x = err_x;
            t.blend_err_0_y = err_y;
        } else {
            t.blend_err_0_x = 0.0;
            t.blend_err_0_y = 0.0;
        }
        t.blend_err_x = t.blend_err_0_x;
        t.blend_err_y = t.blend_err_0_y;
        t.prop_x = fx + t.blend_err_0_x;
        t.prop_y = fy + t.blend_err_0_y;
        t.last_prop_ns = now_ns;
        t.last_update_ns = now_ns;

        // Project filtered position to calibrated screen space
        project_track_coords(t.x, t.y, c, t.norm_x, t.norm_y, t.mm_x, t.mm_y);
        t.pred_x = t.x; t.pred_y = t.y;
        t.pred_norm_x = t.norm_x; t.pred_norm_y = t.norm_y;

        // Lifecycle transitions
        uint32_t req = effective_confirm_req(t.point_count, c);
        if (t.state == 0 || t.state == 1) {
            if (t.confirm_count >= req) {
                t.state = 2; // ACTIVE
                emit_event(out_events, 1, t, now_wall); // touch_down
            } else {
                t.state = 1; // CONFIRMING
            }
        } else if (t.state == 3 || t.state == 4) {
            t.state = 2; // Recovered ACTIVE without ID churn
            emit_event(out_events, 2, t, now_wall); // touch_move
        } else if (t.state == 2) {
            emit_event(out_events, 2, t, now_wall); // touch_move
        }

        if (!t.triggered && t.dwell_sec >= c.dwell_trigger_sec) {
            t.triggered = 1;
            emit_event(out_events, 6, t, now_wall); // trigger
        }
    }

    void project_track_coords(double sx, double sy, const NativeEngineConfig& c,
                              double& out_nx, double& out_ny, double& out_mmx, double& out_mmy) const {
        double min_zx = std::min(c.rect_min_x, c.rect_max_x);
        double max_zx = std::max(c.rect_min_x, c.rect_max_x);
        double min_zy = std::min(c.rect_min_y, c.rect_max_y);
        double max_zy = std::max(c.rect_min_y, c.rect_max_y);
        double circle_r = std::max(0.001, static_cast<double>(c.circle_r));
        double zone_w = (c.zone_shape == 0) ? std::max(0.001, max_zx - min_zx) : (2.0 * circle_r);
        double zone_h = (c.zone_shape == 0) ? std::max(0.001, max_zy - min_zy) : (2.0 * circle_r);
        double cal_off_x = static_cast<double>(c.cal_offset_x_mm) / std::max(1.0f, c.disp_w_mm);
        double cal_off_y = static_cast<double>(c.cal_offset_y_mm) / std::max(1.0f, c.disp_h_mm);
        double dummy_pu, dummy_pv;
        project_stage_to_norm_locked(sx, sy, c, min_zx, max_zy, zone_w, zone_h,
                                     cal_off_x, cal_off_y, out_nx, out_ny, dummy_pu, dummy_pv);
        out_mmx = out_nx * c.disp_w_mm;
        out_mmy = out_ny * c.disp_h_mm;
    }

    static void emit_event(std::vector<NativeEventSnapshot>& evs, uint8_t type,
                           const InternalTrack& t, double now_wall) {
        NativeEventSnapshot ev{};
        ev.track_id = t.id;
        ev.logical_id = t.logical_id;
        ev.event_type = type;
        ev.x = static_cast<float>(t.x);
        ev.y = static_cast<float>(t.y);
        ev.norm_x = static_cast<float>(t.norm_x);
        ev.norm_y = static_cast<float>(t.norm_y);
        ev.mm_x = static_cast<float>(t.mm_x);
        ev.mm_y = static_cast<float>(t.mm_y);
        ev.confidence = (type == 3 || type == 5) ? 0.0f : static_cast<float>(t.confidence);
        ev.dwell_sec = static_cast<float>(t.dwell_sec);
        ev.timestamp = now_wall;
        evs.push_back(ev);
    }

    // Pure, cross-thread-safe kinematic propagation + residual blending
    static void compute_propagated_pos_locked(const InternalTrack& t, const NativeEngineConfig& c,
                                              uint64_t now_ns, double& out_x, double& out_y) {
        double dt_since = (now_ns >= t.last_seen_ns)
            ? std::clamp((now_ns - t.last_seen_ns) * 1e-9, 0.0, 0.14)
            : 0.0;
        uint64_t ref_upd = (t.last_update_ns > 0) ? t.last_update_ns : t.last_seen_ns;
        double dt_blend = (now_ns >= ref_upd)
            ? std::clamp((now_ns - ref_upd) * 1e-9, 0.0, 0.25)
            : 0.0;

        double blend_tau = std::max(0.042, static_cast<double>(c.correction_blend_ms) * 0.001);
        double decay_err = std::exp(-dt_blend / blend_tau);
        double blend_x = t.blend_err_0_x * decay_err;
        double blend_y = t.blend_err_0_y * decay_err;

        double comp_sec = 0.0;
        if (c.latency_comp_enabled && c.measured_latency_ms > 0.0f) {
            comp_sec = std::min(c.measured_latency_ms, c.max_extrapolation_ms) * 0.001;
        } else if (c.prediction_enabled) {
            comp_sec = std::clamp(static_cast<double>(c.prediction_horizon_ms) * 0.001, 0.0, 0.10);
        }

        double tau = dt_since + comp_sec;
        double k_decay = std::max(0.1, static_cast<double>(c.kinematic_decay_rate));
        double tau_eff = (t.speed > c.prediction_vel_deadband)
            ? ((1.0 - std::exp(-k_decay * tau)) / k_decay)
            : 0.0;

        double disp_dx = t.vx * tau_eff;
        double disp_dy = t.vy * tau_eff;
        double max_disp = (c.prediction_enabled && c.max_predict_disp_mm > 0)
            ? (static_cast<double>(c.max_predict_disp_mm) * 0.001)
            : 0.25;
        double disp_mag = std::hypot(disp_dx, disp_dy);
        if (disp_mag > max_disp && disp_mag > 1e-9) {
            double sc = max_disp / disp_mag;
            disp_dx *= sc; disp_dy *= sc;
        }

        out_x = t.x + disp_dx + blend_x;
        out_y = t.y + disp_dy + blend_y;
    }

    // High-FPS smooth kinematic propagation + residual blending
    void fill_track_snapshots_locked(const NativeEngineConfig& c, uint64_t now_ns, bool propagate,
                                     std::vector<NativeTrackSnapshot>& out) {
        out.clear();
        out.reserve(tracks_.size());

        int32_t res_w = std::max(1, c.res_w);
        int32_t res_h = std::max(1, c.res_h);
        int32_t cw = (c.sub_region_enabled && c.canvas_w > 0) ? c.canvas_w : res_w;
        int32_t ch = (c.sub_region_enabled && c.canvas_h > 0) ? c.canvas_h : res_h;
        int32_t ox = c.sub_region_enabled ? c.touch_offset_x : 0;
        int32_t oy = c.sub_region_enabled ? c.touch_offset_y : 0;

        for (auto& t : tracks_) {
            double ox_m = t.x, oy_m = t.y;
            double onx = t.norm_x, ony = t.norm_y;
            double ommx = t.mm_x, ommy = t.mm_y;

            if (propagate) {
                compute_propagated_pos_locked(t, c, now_ns, ox_m, oy_m);
                project_track_coords(ox_m, oy_m, c, onx, ony, ommx, ommy);
            }

            int32_t sx_px = static_cast<int32_t>(std::llround(onx * std::max(1, res_w - 1)));
            int32_t sy_px = static_cast<int32_t>(std::llround(ony * std::max(1, res_h - 1)));
            int32_t cx_px = ox + sx_px;
            int32_t cy_px = oy + sy_px;
            double cnx = c.sub_region_enabled
                ? std::clamp((ox + onx * std::max(1, res_w - 1)) / static_cast<double>(std::max(1, cw - 1)), 0.0, 1.0)
                : onx;
            double cny = c.sub_region_enabled
                ? std::clamp((oy + ony * std::max(1, res_h - 1)) / static_cast<double>(std::max(1, ch - 1)), 0.0, 1.0)
                : ony;

            NativeTrackSnapshot s{};
            s.id = t.id;
            s.logical_id = t.logical_id;
            s.state = t.state;
            s.triggered = t.triggered;
            s.raw_x = static_cast<float>(t.raw_x);
            s.raw_y = static_cast<float>(t.raw_y);
            s.raw_norm_x = static_cast<float>(t.raw_norm_x);
            s.raw_norm_y = static_cast<float>(t.raw_norm_y);
            s.x = static_cast<float>(ox_m);
            s.y = static_cast<float>(oy_m);
            s.norm_x = static_cast<float>(onx);
            s.norm_y = static_cast<float>(ony);
            s.pred_x = static_cast<float>(ox_m);
            s.pred_y = static_cast<float>(oy_m);
            s.pred_norm_x = static_cast<float>(onx);
            s.pred_norm_y = static_cast<float>(ony);
            s.pre_manual_norm_x = static_cast<float>(t.pre_manual_norm_x);
            s.pre_manual_norm_y = static_cast<float>(t.pre_manual_norm_y);
            s.mm_x = static_cast<float>(ommx);
            s.mm_y = static_cast<float>(ommy);
            s.screen_x = sx_px;
            s.screen_y = sy_px;
            s.canvas_x = cx_px;
            s.canvas_y = cy_px;
            s.canvas_norm_x = static_cast<float>(cnx);
            s.canvas_norm_y = static_cast<float>(cny);
            s.vx = static_cast<float>(t.vx);
            s.vy = static_cast<float>(t.vy);
            s.speed = static_cast<float>(t.speed);
            s.confidence = static_cast<float>(t.confidence);
            s.radius_m = static_cast<float>(t.radius_m);
            s.dwell_sec = static_cast<float>(t.dwell_sec);
            s.point_count = t.point_count;
            s.age_frames = t.age_frames;
            s.missed_frames = t.missed_frames;
            s.uncertainty_mm = static_cast<float>(t.uncertainty_mm);
            out.push_back(s);
        }
    }

    void record_timing_sample(float proc_us, uint64_t now_ns) {
        proc_us_last_.store(proc_us, std::memory_order_relaxed);
        proc_samples_[proc_idx_ % 256] = proc_us;
        proc_idx_++;
        if (last_batch_ns_ > 0 && now_ns > last_batch_ns_) {
            float dt_ms = static_cast<float>((now_ns - last_batch_ns_) * 1e-6);
            interval_samples_[interval_idx_ % 128] = dt_ms;
            interval_idx_++;
        }
        last_batch_ns_ = now_ns;

        if ((proc_idx_ & 15) == 0) {
            int n = std::min<int>(proc_idx_, 256);
            float tmp[256];
            std::memcpy(tmp, proc_samples_, n * sizeof(float));
            std::sort(tmp, tmp + n);
            proc_us_p50_.store(tmp[n / 2], std::memory_order_relaxed);
            proc_us_p95_.store(tmp[static_cast<int>(n * 0.95f)], std::memory_order_relaxed);

            int ni = std::min<int>(interval_idx_, 128);
            if (ni > 0) {
                double sum = 0.0;
                for (int i = 0; i < ni; ++i) sum += interval_samples_[i];
                frame_interval_ms_mean_.store(static_cast<float>(sum / ni), std::memory_order_relaxed);
            }
        }
    }

    // ========================================================================
    // Native Win32 Low-Latency Serial Reader Thread
    // ========================================================================
    void serial_loop() {
        SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST);
        uint8_t rx_buf[8192];
        double backoff = 0.25;

        while (serial_running_.load(std::memory_order_acquire)) {
            std::string port;
            int32_t baud;
            bool send_start;
            {
                std::lock_guard<std::mutex> lk(cfg_mtx_);
                port = serial_port_name_;
                baud = serial_baudrate_;
                send_start = send_start_cmd_;
            }

            std::string win_port = "\\\\.\\" + port;
            HANDLE hCom = CreateFileA(
                win_port.c_str(), GENERIC_READ | GENERIC_WRITE, 0, nullptr,
                OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);

            if (hCom == INVALID_HANDLE_VALUE) {
                is_serial_connected_.store(false, std::memory_order_release);
                is_streaming_.store(false, std::memory_order_release);
                Sleep(static_cast<DWORD>(backoff * 1000.0));
                backoff = std::min(backoff * 1.5, 4.0);
                continue;
            }

            SetupComm(hCom, 65536, 16384);
            PurgeComm(hCom, PURGE_RXABORT | PURGE_TXABORT | PURGE_RXCLEAR | PURGE_TXCLEAR);

            DCB dcb{};
            dcb.DCBlength = sizeof(DCB);
            if (GetCommState(hCom, &dcb)) {
                dcb.BaudRate = static_cast<DWORD>(baud);
                dcb.ByteSize = 8;
                dcb.Parity = NOPARITY;
                dcb.StopBits = ONESTOPBIT;
                dcb.fBinary = TRUE;
                dcb.fOutxCtsFlow = FALSE;
                dcb.fOutxDsrFlow = FALSE;
                dcb.fDtrControl = DTR_CONTROL_ENABLE;
                dcb.fRtsControl = RTS_CONTROL_DISABLE;
                dcb.fOutX = FALSE;
                dcb.fInX = FALSE;
                SetCommState(hCom, &dcb);
            }

            // Ultra-low-latency timeouts: return immediately once bytes arrive (1ms gap / 2ms total)
            COMMTIMEOUTS to{};
            to.ReadIntervalTimeout = 1;
            to.ReadTotalTimeoutMultiplier = 0;
            to.ReadTotalTimeoutConstant = 2;
            to.WriteTotalTimeoutConstant = 200;
            SetCommTimeouts(hCom, &to);

            if (send_start) {
                uint8_t cmd[8] = {0x54, 0xA0, 0x04, 0, 0, 0, 0, 0};
                cmd[7] = cal_crc8(cmd, 7);
                DWORD wr = 0;
                WriteFile(hCom, cmd, sizeof(cmd), &wr, nullptr);
            }

            is_serial_connected_.store(true, std::memory_order_release);
            reconnect_count_.fetch_add(1, std::memory_order_relaxed);
            backoff = 0.25;
            uint64_t last_rx_ns = qpc_now_ns();
            serial_rx_buf_.clear();

            while (serial_running_.load(std::memory_order_acquire)) {
                DWORD bytes_read = 0;
                BOOL ok = ReadFile(hCom, rx_buf, sizeof(rx_buf), &bytes_read, nullptr);
                if (!ok) {
                    // Port disconnected or error
                    break;
                }
                uint64_t now_ns = qpc_now_ns();
                if (bytes_read > 0) {
                    last_rx_ns = now_ns;
                    is_streaming_.store(true, std::memory_order_relaxed);
                    feed_serial_bytes(rx_buf, static_cast<int32_t>(bytes_read), now_ns);
                } else {
                    if ((now_ns - last_rx_ns) > 3000000000ULL) {
                        // 3s watchdog timeout -> reconnect
                        is_streaming_.store(false, std::memory_order_relaxed);
                        break;
                    }
                }
            }

            is_serial_connected_.store(false, std::memory_order_release);
            is_streaming_.store(false, std::memory_order_release);
            CloseHandle(hCom);
        }
    }

    // ========================================================================
    // High-Resolution 120 / 240 Hz UDP Output Thread
    // ========================================================================
    bool open_udp_socket_locked() {
        close_udp_socket_locked();
        udp_sock_ = ::socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP);
        if (udp_sock_ == INVALID_SOCKET) {
            record_udp_error_locked("socket() failed");
            return false;
        }
        int sndbuf = 262144;
        setsockopt(udp_sock_, SOL_SOCKET, SO_SNDBUF, reinterpret_cast<const char*>(&sndbuf), sizeof(sndbuf));
        std::memset(&udp_dest_addr_, 0, sizeof(udp_dest_addr_));
        udp_dest_addr_.sin_family = AF_INET;
        udp_dest_addr_.sin_port = htons(cfg_.udp_port);
        if (inet_pton(AF_INET, cfg_.udp_host, &udp_dest_addr_.sin_addr) != 1) {
            // Fallback localhost
            inet_pton(AF_INET, "127.0.0.1", &udp_dest_addr_.sin_addr);
        }
        udp_sock_valid_ = true;
        last_udp_error_[0] = '\0';
        return true;
    }

    void close_udp_socket() {
        std::lock_guard<std::mutex> lk(udp_mtx_);
        close_udp_socket_locked();
    }

    void close_udp_socket_locked() {
        if (udp_sock_ != INVALID_SOCKET) {
            ::closesocket(udp_sock_);
            udp_sock_ = INVALID_SOCKET;
        }
        udp_sock_valid_ = false;
    }

    void record_udp_error_locked(const char* msg) {
        std::snprintf(last_udp_error_, sizeof(last_udp_error_), "%s (err=%d)", msg, WSAGetLastError());
        udp_send_errors_.fetch_add(1, std::memory_order_relaxed);
    }

    void udp_loop() {
        SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_ABOVE_NORMAL);
        HANDLE timer = CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION, TIMER_ALL_ACCESS);
        if (!timer) {
            timer = CreateWaitableTimerW(nullptr, FALSE, nullptr);
        }

        std::vector<uint8_t> pkt_buf(32768);
        uint64_t fps_window_start_ns = qpc_now_ns();
        uint32_t fps_window_pkts = 0;
        uint64_t last_send_ns = 0;

        int32_t rate = 120;
        {
            std::lock_guard<std::mutex> lk(cfg_mtx_);
            rate = std::clamp(cfg_.udp_rate_hz, 30, 500);
        }
        uint64_t period_ns = static_cast<uint64_t>(1000000000ULL / rate);
        uint64_t next_tick_ns = qpc_now_ns() + period_ns;

        auto arm_deadline_timer = [&](uint64_t target_ns) {
            uint64_t cur = qpc_now_ns();
            int64_t rem_ns = static_cast<int64_t>(target_ns) - static_cast<int64_t>(cur);
            if (rem_ns < 200000LL) rem_ns = 200000LL;
            LARGE_INTEGER due;
            due.QuadPart = -(rem_ns / 100LL);
            SetWaitableTimer(timer, &due, 0, nullptr, nullptr, FALSE);
        };
        arm_deadline_timer(next_tick_ns);

        HANDLE handles[2] = {timer, fresh_udp_event_};

        while (udp_running_.load(std::memory_order_acquire)) {
            DWORD w = WaitForMultipleObjects(2, handles, FALSE, 50);
            if (!udp_running_.load(std::memory_order_acquire)) break;

            NativeEngineConfig local_cfg;
            {
                std::lock_guard<std::mutex> lk(cfg_mtx_);
                local_cfg = cfg_;
            }
            int32_t new_rate = std::clamp(local_cfg.udp_rate_hz, 30, 500);
            if (new_rate != rate) {
                rate = new_rate;
                period_ns = static_cast<uint64_t>(1000000000ULL / rate);
                next_tick_ns = qpc_now_ns() + period_ns;
                arm_deadline_timer(next_tick_ns);
            }

            uint64_t now_ns = qpc_now_ns();
            if (w == WAIT_OBJECT_0 || w == WAIT_TIMEOUT) {
                if (now_ns > next_tick_ns + period_ns * 2ULL) {
                    next_tick_ns = now_ns + period_ns;
                } else {
                    next_tick_ns += period_ns;
                    if (next_tick_ns <= now_ns) {
                        next_tick_ns = now_ns + std::max<uint64_t>(200000ULL, period_ns / 2ULL);
                    }
                }
                arm_deadline_timer(next_tick_ns);
            } else if (w == WAIT_OBJECT_0 + 1) {
                // Coalesce burst wakes < 2ms apart to prevent flooding >500Hz
                if (now_ns - last_send_ns < 2000000ULL) {
                    continue;
                }
            }

            if (!local_cfg.udp_enabled) continue;

            int32_t plen = build_udp_packet(local_cfg.udp_format, pkt_buf.data(), static_cast<int32_t>(pkt_buf.size()));
            if (plen > 0) {
                std::lock_guard<std::mutex> lk(udp_mtx_);
                if (!udp_sock_valid_) open_udp_socket_locked();
                if (udp_sock_valid_) {
                    int sent = ::sendto(udp_sock_, reinterpret_cast<const char*>(pkt_buf.data()), plen, 0,
                        reinterpret_cast<const sockaddr*>(&udp_dest_addr_), sizeof(udp_dest_addr_));
                    if (sent == SOCKET_ERROR) {
                        record_udp_error_locked("UDP sendto error");
                    } else {
                        uint64_t sent_done_ns = qpc_now_ns();
                        udp_packets_sent_.fetch_add(1, std::memory_order_relaxed);
                        fps_window_pkts++;
                        last_send_ns = sent_done_ns;
                        uint64_t rx_ns = last_flush_arrival_ns_.exchange(0, std::memory_order_relaxed);
                        if (rx_ns > 0 && sent_done_ns >= rx_ns) {
                            serial_to_udp_ms_last_.store(
                                static_cast<float>((sent_done_ns - rx_ns) * 1e-6),
                                std::memory_order_relaxed
                            );
                        }
                    }
                }
            }

            double win_s = (now_ns - fps_window_start_ns) * 1e-9;
            if (win_s >= 0.5) {
                measured_udp_hz_.store(static_cast<float>(fps_window_pkts / win_s), std::memory_order_relaxed);
                fps_window_start_ns = now_ns;
                fps_window_pkts = 0;
            }
        }

        if (timer) CloseHandle(timer);
    }

    // Config & calibration LUTs
    std::mutex cfg_mtx_;
    NativeEngineConfig cfg_{};
    bool bg_calibrated_ = false;
    int32_t bg_num_bins_ = 0;
    double bg_bin_res_deg_ = 0.5;
    double bg_default_tol_m_ = 0.05;
    std::vector<float> bg_medians_;
    std::vector<float> bg_stds_;
    std::vector<uint32_t> bg_hits_;
    WarpLut local_warp_lut_;
    WarpLut manual_grid_lut_;
    bool has_zone_arc_ = false;
    double zone_arc_start_deg_ = 0.0;
    double zone_arc_end_deg_ = 360.0;
    double zone_arc_span_deg_ = 360.0;

    // Serial & Assembler state
    std::string serial_port_name_;
    int32_t serial_baudrate_ = 230400;
    bool send_start_cmd_ = false;
    std::atomic<bool> serial_running_{false};
    std::thread serial_thread_;
    std::vector<uint8_t> serial_rx_buf_;
    std::vector<NativeRawPoint> rev_accum_pts_;
    double rev_last_angle_ = 0.0;
    double last_cont_dist_m_ = 0.0;
    bool has_last_cont_dist_ = false;
    std::vector<NativeStagePoint> ui_rev_stage_pts_;
    NativeFilterStats ui_rev_stats_{};
    std::vector<NativeStagePoint> sector_accum_pts_;
    bool sector_started_ = false;
    double sector_start_deg_ = 0.0;
    double sector_last_deg_ = 0.0;
    double sector_span_deg_ = 0.0;
    bool has_pending_fg_ = false;
    double last_fg_angle_ = 0.0;
    double last_fg_dist_m_ = 1.0;

    // Tracker & Snapshot state
    std::mutex state_mtx_;
    std::vector<NativeStagePoint> active_stage_pts_;
    std::vector<NativeStagePoint> latest_snapshot_pts_;
    std::vector<InternalTrack> tracks_;
    std::vector<InternalCluster> scratch_clusters_;
    std::vector<NativeEventSnapshot> scratch_events_;
    std::vector<NativeEventSnapshot> pending_events_;
    uint32_t next_track_id_ = 1;
    NativeFilterStats last_filter_stats_{};
    uint32_t last_point_count_ = 0;
    uint32_t last_cluster_count_ = 0;

    // UDP Transmitter
    std::mutex udp_mtx_;
    SOCKET udp_sock_ = INVALID_SOCKET;
    sockaddr_in udp_dest_addr_{};
    bool udp_sock_valid_ = false;
    std::atomic<bool> udp_running_{false};
    std::thread udp_thread_;
    HANDLE fresh_udp_event_ = nullptr;
    std::atomic<uint32_t> udp_seq_{0};
    char last_udp_error_[128] = "";

    // Telemetry counters
    std::atomic<uint64_t> bytes_received_{0};
    std::atomic<uint64_t> packets_received_{0};
    std::atomic<uint64_t> packets_decoded_{0};
    std::atomic<uint64_t> crc_failures_{0};
    std::atomic<uint64_t> discarded_bytes_{0};
    std::atomic<uint64_t> invalid_samples_{0};
    std::atomic<uint64_t> completed_scans_{0};
    std::atomic<uint64_t> sector_flushes_{0};
    std::atomic<uint64_t> udp_packets_sent_{0};
    std::atomic<uint64_t> udp_send_errors_{0};
    std::atomic<uint32_t> reconnect_count_{0};
    std::atomic<bool> is_serial_connected_{false};
    std::atomic<bool> is_streaming_{false};
    std::atomic<float> last_sensor_hz_{10.0f};
    std::atomic<float> measured_udp_hz_{0.0f};
    std::atomic<float> proc_us_last_{0.0f};
    std::atomic<float> proc_us_p50_{0.0f};
    std::atomic<float> proc_us_p95_{0.0f};
    std::atomic<float> frame_interval_ms_mean_{0.0f};
    std::atomic<float> serial_to_udp_ms_last_{0.0f};
    std::atomic<uint64_t> last_flush_arrival_ns_{0};

    float proc_samples_[256] = {};
    int proc_idx_ = 0;
    float interval_samples_[128] = {};
    int interval_idx_ = 0;
    uint64_t last_batch_ns_ = 0;
};

// ============================================================================
// C-ABI Wrappers
// ============================================================================

extern "C" {

LIDAR_API void* lidar_engine_create() {
    return new LidarEngine();
}

LIDAR_API void lidar_engine_destroy(void* handle) {
    delete static_cast<LidarEngine*>(handle);
}

LIDAR_API void lidar_engine_set_config(void* handle, const NativeEngineConfig* cfg) {
    if (handle && cfg) static_cast<LidarEngine*>(handle)->set_config(*cfg);
}

LIDAR_API void lidar_engine_set_background(void* handle, const float* medians_m, const float* stds_m,
                                           const uint32_t* hits, int32_t num_bins, float default_tol_m, uint8_t calibrated) {
    if (handle) static_cast<LidarEngine*>(handle)->set_background(medians_m, stds_m, hits, num_bins, default_tol_m, calibrated);
}

LIDAR_API void lidar_engine_set_warp_lut(void* handle, int32_t lut_type, int32_t grid_w, int32_t grid_h,
                                         float u_min, float u_max, float v_min, float v_max,
                                         const float* du_grid, const float* dv_grid) {
    if (handle) static_cast<LidarEngine*>(handle)->set_warp_lut(lut_type, grid_w, grid_h, u_min, u_max, v_min, v_max, du_grid, dv_grid);
}

LIDAR_API int32_t lidar_engine_start_serial(void* handle, const char* port_name, int32_t baudrate, uint8_t send_start_cmd) {
    return handle ? static_cast<LidarEngine*>(handle)->start_serial(port_name, baudrate, send_start_cmd) : 0;
}

LIDAR_API void lidar_engine_stop_serial(void* handle) {
    if (handle) static_cast<LidarEngine*>(handle)->stop_serial();
}

LIDAR_API void lidar_engine_start_udp_loop(void* handle) {
    if (handle) static_cast<LidarEngine*>(handle)->start_udp_loop();
}

LIDAR_API void lidar_engine_stop_udp_loop(void* handle) {
    if (handle) static_cast<LidarEngine*>(handle)->stop_udp_loop();
}

LIDAR_API int32_t lidar_engine_send_test_udp(void* handle) {
    return handle ? static_cast<LidarEngine*>(handle)->send_test_udp() : 0;
}

LIDAR_API int32_t lidar_engine_feed_serial_bytes(void* handle, const uint8_t* data, int32_t len, uint64_t arrival_ns) {
    return handle ? static_cast<LidarEngine*>(handle)->feed_serial_bytes(data, len, arrival_ns) : 0;
}

LIDAR_API int32_t lidar_engine_process_raw_frame(
    void* handle, const NativeRawPoint* raw_pts, int32_t count, float speed_hz,
    uint8_t is_calibrating, uint8_t drop_background,
    NativeStagePoint* out_stage_pts, int32_t max_stage_pts,
    NativeTrackSnapshot* out_tracks, int32_t max_tracks, int32_t* out_track_count,
    NativeEventSnapshot* out_events, int32_t max_events, int32_t* out_event_count
) {
    if (!handle) return 0;
    return static_cast<LidarEngine*>(handle)->process_raw_frame(
        raw_pts, count, speed_hz, is_calibrating, drop_background,
        out_stage_pts, max_stage_pts, out_tracks, max_tracks, out_track_count,
        out_events, max_events, out_event_count);
}

LIDAR_API void lidar_engine_reset_tracker(void* handle) {
    if (handle) static_cast<LidarEngine*>(handle)->reset_tracker();
}

LIDAR_API void lidar_engine_get_snapshot(
    void* handle, NativeTrackSnapshot* out_tracks, int32_t max_tracks, int32_t* out_track_count,
    NativeStagePoint* out_points, int32_t max_points, int32_t* out_point_count, NativeEngineTelemetry* out_telemetry
) {
    if (handle) static_cast<LidarEngine*>(handle)->get_snapshot(
        out_tracks, max_tracks, out_track_count, out_points, max_points, out_point_count, out_telemetry);
}

LIDAR_API int32_t lidar_engine_build_udp_packet(void* handle, uint8_t format, uint8_t* out_buf, int32_t max_buf_len) {
    return handle ? static_cast<LidarEngine*>(handle)->build_udp_packet(format, out_buf, max_buf_len) : 0;
}

} // extern "C"
