"""
GIAO DIỆN WEB DASHBOARD THEO DÕI BỘ LỌC CỔ PHIẾU TRADINGVIEW THỜI GIAN THỰC
Chạy lệnh: streamlit run tv_dashboard_web.py
Hỗ trợ 4 tiêu chí lọc kỹ thuật mạnh mẽ:
1. [ĐK 1 (Cũ)]: Tuần (1W) MACD cắt lên Signal Cam.
2. [ĐK 2 (Mới)]: Tuần MACD > Cam hướng lên, Hist đổi màu | Ngày Hist đổi màu, MACD hướng lên Cam.
3. [ĐK 3 (Mới thêm)]: Kết hợp Volume-Trend Order Block Engine & SR Breaks and Resets:
                     Tìm cổ phiếu theo Ngày đang ở điểm BREAK RES hoặc GẦN ĐÁY HỘP XANH (Hỗ trợ).
4. [ĐK 4 (Sắp Break Res)]: Cổ phiếu chưa Break Res nhưng đang nén lực trong/sát Hộp Đỏ kháng cự (<= 3.0%),
                           Nến Tuần & Ngày xanh, MACD > Signal (1W & 1D), Mua tuần >= 55%, Mua 5 phiên >= 60%, Vol5 >= 0.85x.
"""

import streamlit as st
import pandas as pd
import numpy as np
import requests
import time
import json
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

from tv_screener_realtime import (
    _is_month_buy_candle,
    check_condition_3_break_or_retest,
    check_condition_4_near_break_res,
    classify_filter_conditions,
    get_hist_color_4c,
)

# Cấu hình trang Streamlit
st.set_page_config(
    page_title="TradingView VN-Index Screener (Đa Chỉ Báo & Đa Khung)",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Tùy chỉnh CSS giao diện chuyên nghiệp và tối ưu cho mobile
st.markdown("""
<style>
    .main-header {
        font-size: 22px;
        font-weight: 700;
        color: #1E88E5;
        margin-bottom: 4px;
    }
    .sub-header {
        font-size: 13px;
        color: #444;
        margin-bottom: 14px;
        line-height: 1.6;
    }
    .block-container {
        padding-top: 1.2rem;
        padding-bottom: 2rem;
    }
</style>
""", unsafe_allow_html=True)

def rating_to_text(val):
    if val is None:
        return "N/A"
    if val >= 0.5:
        return "Mua mạnh"
    elif val > 0.1:
        return "Mua"
    elif val <= -0.5:
        return "Bán mạnh"
    elif val < -0.1:
        return "Bán"
    else:
        return "Trung tính"

# Khởi tạo session TradingView
@st.cache_resource
def get_tv_session():
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://vn.tradingview.com/"
    })
    login_url = "https://www.tradingview.com/accounts/signin/"
    payload = {
        "username": "quanvcb@gmail.com",
        "password": "Quochien@2021",
        "remember": "true"
    }
    try:
        r = session.post(login_url, data=payload, timeout=10)
        if r.status_code == 200 and not r.json().get("error"):
            return session, "quan357 (Đã kết nối)"
    except Exception:
        pass
    return session, "Khách (Chế độ công khai)"

def fetch_daily_bars_parallel(symbols):
    now = int(time.time())
    from_t = now - 2500 * 86400

    def _fetch_one(sym):
        url = f"https://dchart-api.vndirect.com.vn/dchart/history?symbol={sym}&resolution=D&from={from_t}&to={now}"
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=7)
            d = r.json()
            if d.get("s") == "ok" and len(d.get("c", [])) >= 25:
                return sym, d
        except Exception:
            pass
        return sym, None

    bars_map = {}
    with ThreadPoolExecutor(max_workers=25) as executor:
        for sym, d in executor.map(_fetch_one, symbols):
            if d:
                bars_map[sym] = d
    return bars_map

# Hàm lấy dữ liệu bộ lọc TradingView Scanner API đa điều kiện (có cache 60s)
@st.cache_data(ttl=60)
def fetch_screener_data():
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://vn.tradingview.com/"
    })

    scan_url = "https://scanner.tradingview.com/vietnam/scan"
    payload = {
        "filter": [
            {"left": "exchange", "operation": "equal", "right": "HOSE"},
            {"left": "type", "operation": "equal", "right": "stock"}
        ],
        "options": {"lang": "vi"},
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": [
            "name",                     # 0: Mã cổ phiếu
            "description",              # 1: Tên doanh nghiệp
            "close",                    # 2: Giá đóng cửa
            "change",                   # 3: % Thay đổi
            "volume",                   # 4: Khối lượng
            "MACD.macd",                # 5: MACD Ngày (1D)
            "MACD.signal",              # 6: Signal Ngày (1D)
            "MACD.hist",                # 7: Histogram Ngày (1D)
            "MACD.macd[1]",             # 8: MACD Ngày nến trước [1]
            "MACD.signal[1]",           # 9: Signal Ngày nến trước [1]
            "MACD.hist[1]",             # 10: Histogram Ngày nến trước [1]
            "MACD.macd[2]",             # 11: MACD Ngày nến [2]
            "MACD.signal[2]",           # 12: Signal Ngày nến [2]
            "MACD.hist[2]",             # 13: Histogram Ngày nến [2]
            "MACD.macd|1W",             # 14: MACD Tuần (1W)
            "MACD.signal|1W",           # 15: Signal Tuần (1W)
            "MACD.hist|1W",             # 16: Histogram Tuần (1W)
            "MACD.macd[1]|1W",          # 17: MACD Tuần nến trước [1]
            "MACD.signal[1]|1W",        # 18: Signal Tuần nến trước [1]
            "MACD.hist[1]|1W",          # 19: Histogram Tuần nến trước [1]
            "RSI",                      # 20: RSI
            "Recommend.All",            # 21: Xếp hạng kỹ thuật tổng hợp
            "Recommend.MA",             # 22: Đánh giá MA
            "Recommend.Other",          # 23: Đánh giá Dao động
            "open|1M",                  # 24: Giá mở cửa Tháng (1M)
            "close|1M",                 # 25: Giá đóng cửa Tháng (1M)
            "change|1M",                # 26: % Thay đổi Tháng (1M)
            "Recommend.All|1M"          # 27: Đánh giá Kỹ thuật Tháng (1M)
        ],
        "range": [0, 500]
    }

    try:
        res = session.post(scan_url, json=payload, timeout=20)
        if res.status_code == 200:
            data = res.json()
            items = data.get("data", [])

            active_symbols = [
                it["d"][0] for it in items
                if len(it.get("d", [])) >= 28 and it["d"][0] and it["d"][4] and it["d"][4] >= 10000
                and _is_month_buy_candle(it["d"][24], it["d"][25], it["d"][26], it["d"][27])
            ]
            daily_bars_map = fetch_daily_bars_parallel(active_symbols)

            records = []
            for item in items:
                d = item.get("d", [])
                if len(d) < 28:
                    continue

                sym = d[0]
                desc = d[1]
                close = d[2]
                change = round(d[3], 2) if d[3] is not None else 0.0
                vol = int(d[4]) if d[4] is not None else 0

                o_m, c_m, chg_m, rec_m = d[24], d[25], d[26], d[27]

                # 0. ĐIỀU KIỆN CHUNG: NẾN THÁNG PHẢI LÀ NẾN MUA (Nến xanh / Tăng điểm)
                if not _is_month_buy_candle(o_m, c_m, chg_m, rec_m):
                    continue  # Bỏ qua ngay lập tức nếu nến tháng không phải nến mua

                month_candle_desc = f"🟢 Mua ({chg_m:+.1f}%)" if chg_m is not None else "🟢 Mua"

                m_d, s_d, h_d = d[5], d[6], d[7]
                m_d1, s_d1, h_d1 = d[8], d[9], d[10]
                m_d2, s_d2, h_d2 = d[11], d[12], d[13]

                m_w, s_w, h_w = d[14], d[15], d[16]
                m_w1, s_w1, h_w1 = d[17], d[18], d[19]

                rsi = round(d[20], 2) if d[20] is not None else 0.0

                # 1. ĐIỀU KIỆN 1 (ĐK CŨ): Tuần MACD cắt lên Signal
                cond_old = False
                if m_w is not None and s_w is not None and m_w1 is not None and s_w1 is not None:
                    if m_w1 <= s_w1 and m_w > s_w:
                        cond_old = True

                # 2. ĐIỀU KIỆN 2 (ĐK MỚI): MACD Tuần & Ngày động lượng tăng
                cond_new = False
                day_detail = ""
                if (m_w is not None and m_w1 is not None and s_w is not None and h_w is not None and h_w1 is not None):
                    week_green_up = (m_w > m_w1)
                    week_above_cam = (m_w > s_w)
                    week_hist_change = ((h_w1 <= 0 and h_w > 0) or (h_w > h_w1))

                    if week_green_up and week_above_cam and week_hist_change:
                        if (m_d is not None and m_d1 is not None and s_d is not None and 
                            h_d is not None and h_d1 is not None and h_d2 is not None):
                            c_d = get_hist_color_4c(h_d, h_d1)
                            c_d1 = get_hist_color_4c(h_d1, h_d2)
                            day_hist_change = (c_d != c_d1 and c_d in ["Đỏ nhạt", "Xanh đậm"])
                            day_green_up = (m_d > m_d1)

                            if day_hist_change and day_green_up:
                                cond_new = True
                                if m_d <= s_d:
                                    day_detail = f"{c_d1} ➔ {c_d} (Dưới cam)"
                                else:
                                    day_detail = f"{c_d1} ➔ {c_d} (Trên cam)"

                # 3. ĐIỀU KIỆN 3: Volume-Trend OB & SR: Break Res HOẶC Retest
                cond_sr_ob = False
                sr_ob_type = ""
                sr_ob_detail = ""
                cond_near_break = False
                near_break_detail = ""
                bars = daily_bars_map.get(sym)
                if bars:
                    is_match, info = check_condition_3_break_or_retest(bars)
                    if is_match:
                        cond_sr_ob = True
                        sr_ob_type = info.get("type", "")
                        sr_ob_detail = info.get("desc", "")
                    # 4. ĐIỀU KIỆN 4: Cổ phiếu SẮP BREAK RES
                    is_near, near_info = check_condition_4_near_break_res(
                        bars, m_w=m_w, s_w=s_w, m_d=m_d, s_d=s_d
                    )
                    if is_near:
                        cond_near_break = True
                        near_break_detail = near_info.get("desc", "")

                # Phân loại nhãn và khóa lọc
                filter_cond_badge, filter_cond_key, cond_rank = classify_filter_conditions(
                    cond_old, cond_new, cond_sr_ob, sr_ob_type, cond_near_break
                )
                if filter_cond_badge is None:
                    continue  # Bỏ qua nếu không đạt điều kiện nào

                # Xếp hạng tổng thể
                rec_all = rating_to_text(d[21])
                if "Mua mạnh" in rec_all:
                    rec_badge = "🟢 Mua mạnh"
                elif "Mua" in rec_all:
                    rec_badge = "🟢 Mua"
                elif "Bán mạnh" in rec_all:
                    rec_badge = "🔴 Bán mạnh"
                elif "Bán" in rec_all:
                    rec_badge = "🔴 Bán"
                else:
                    rec_badge = "🟡 Trung tính"

                # Đánh giá MA / Dao động
                rec_ma = rating_to_text(d[22])
                rec_osc = rating_to_text(d[23])
                ma_osc_str = f"MA: {rec_ma}, Dao động: {rec_osc}"

                tv_url = f"https://vn.tradingview.com/chart/xKsA49eB/?symbol=HOSE:{sym}"
                
                records.append({
                    "Mã CP": sym,
                    "ĐK Lọc": filter_cond_badge,
                    "Nến Tháng": month_candle_desc,
                    "cond_key": filter_cond_key,
                    "cond_rank": cond_rank,
                    "is_sr": cond_sr_ob,
                    "sr_type": sr_ob_type,
                    "is_near_break": cond_near_break,
                    "is_new": cond_new,
                    "is_old": cond_old,
                    "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)": sr_ob_detail if sr_ob_detail else "Chưa xuất hiện",
                    "Chi tiết ĐK 4 (Sắp Break Res)": near_break_detail if near_break_detail else "Chưa xuất hiện",
                    "Xếp hạng kỹ thuật": rec_badge,
                    "Đánh giá MA / Dao động": ma_osc_str,
                    "Xem Biểu đồ TV": tv_url,
                    "Giá (đ)": close,
                    "Thay đổi (%)": change,
                    "Khối lượng": vol,
                    "MACD (1W)": round(m_w, 2) if m_w is not None else 0.0,
                    "Signal (1W)": round(s_w, 2) if s_w is not None else 0.0,
                    "Histogram (1W)": round(h_w, 2) if h_w is not None else 0.0,
                    "MACD (1D)": round(m_d, 2) if m_d is not None else 0.0,
                    "Signal (1D)": round(s_d, 2) if s_d is not None else 0.0,
                    "Histogram (1D)": round(h_d, 2) if h_d is not None else 0.0,
                    "Chi tiết Ngày": day_detail if day_detail else "Tuần cắt lên",
                    "RSI": rsi,
                    "Tên Doanh Nghiệp": desc
                })
            if records:
                try:
                    cache_str = json.dumps(records, ensure_ascii=False, indent=2)
                    with open("screener_cache.json", "w", encoding="utf-8") as f:
                        f.write(cache_str)
                except Exception:
                    pass
                return pd.DataFrame(records)
    except Exception as e:
        pass

    # Tự động nạp dữ liệu cache dự phòng nếu kết nối mạng từ server đám mây bị nghẽn
    try:
        import os
        if os.path.exists("screener_cache.json"):
            return pd.read_json("screener_cache.json")
    except Exception:
        pass

    return pd.DataFrame()

# Khởi tạo Session
session, auth_status = get_tv_session()

# Sidebar điều khiển
with st.sidebar:
    st.markdown("## 📊 **TradingView**")
    st.markdown("### ⚙️ Cấu Hình Bộ Lọc")
    st.markdown(f"**Tài khoản:** `{auth_status}`")
    st.markdown(f"**Bố cục biểu đồ:** `Volume-Trend OB & SR Breaks`")
    
    st.markdown("---")
    
    cond_filter_opt = st.selectbox(
        "🎯 Lọc theo điều kiện:",
        [
            "Tất cả", 
            "Chỉ ĐK 4 (Sắp Break Res)",
            "Chỉ ĐK 3 (Break Res HOẶC Đáy Hộp Xanh)",
            "Chỉ Điểm Break Res (ĐK 3)",
            "Chỉ Đáy Hộp Xanh (Tuần & Ngày)",
            "Chỉ Đáy Hộp Xanh Tuần (1W)",
            "Chỉ Đáy Hộp Xanh Ngày (1D)",
            "Chỉ ĐK mới (Tuần MACD > Cam, Ngày hướng lên)", 
            "Chỉ ĐK cũ (Tuần MACD cắt lên Cam)", 
            "Đạt từ 2 ĐK trở lên (Kết hợp)",
            "Chỉ Cả 3 ĐK (Siêu hội tụ)"
        ],
        index=0
    )

    auto_refresh = st.checkbox("🔄 Tự động cập nhật (Realtime)", value=False)
    refresh_rate = st.selectbox("Tần suất làm mới", [15, 30, 60, 120], index=1, format_func=lambda x: f"{x} giây")
    
    min_vol = st.number_input("Khối lượng tối thiểu (CP):", min_value=0, value=0, step=5000)
    search_sym = st.text_input("🔍 Tìm nhanh mã CP:").upper().strip()
    
    if st.button("🚀 Quét Lại Ngay", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

# Tiêu đề giao diện
st.markdown('<div class="main-header">📈 BỘ LỌC CỔ PHIẾU REALTIME - TRADINGVIEW</div>', unsafe_allow_html=True)
st.markdown(f"""
<div class="sub-header">
    • <b>[ĐIỀU KIỆN CHUNG]:</b> 100% Nến Tháng (1M) phải là <b>Nến Mua (Nến xanh / Tăng điểm)</b>.<br>
    • <b>[ĐK 1 (Cũ)]:</b> Tuần (1W) MACD Xanh cắt lên Signal Cam.<br>
    • <b>[ĐK 2 (Mới)]:</b> Tuần (1W) MACD Xanh hướng lên & nằm trên Signal Cam, Histogram đổi màu | Ngày (1D) Histogram đổi màu, MACD Xanh hướng lên Signal Cam.<br>
    • <b>[ĐK 3 (MỚI)]:</b> Kết hợp <b>Volume-Trend Order Block Engine</b> & <b>SR Breaks and Resets</b> (Tìm cổ phiếu đang ở điểm <b>Break Res</b> hoặc <b>Gần Đáy Hộp Xanh Đã Hình Thành (1W/1D)</b>, Nến tuần &amp; ngày xanh, tổng khối lượng <b>Buy từ ngày tạo hộp &gt; 50%</b>).<br>
    • <b>[ĐK 4 (SẮP BREAK RES)]:</b> Cảnh báo sớm cổ phiếu chưa Break Res nhưng đang nén lực <b>trong hoặc sát Hộp Đỏ (&le; 3.0% tới mép trên)</b>, Nến Tuần &amp; Ngày xanh, <b>MACD &gt; Signal (1W &amp; 1D)</b>, Mua tuần &ge; 55%, Mua 5 phiên &ge; 60%, Vol5 &ge; 0.85x.<br>
    • Cập nhật: <b>{datetime.now().strftime("%H:%M:%S - %d/%m/%Y")}</b>
</div>
""", unsafe_allow_html=True)

# Lấy dữ liệu
df_stocks = fetch_screener_data()

if df_stocks.empty:
    st.warning("⚠️ Hiện tại không lấy được danh sách hoặc không có mã nào thỏa mãn điều kiện.")
else:
    if "is_near_break" not in df_stocks.columns:
        df_stocks["is_near_break"] = False
    if "Chi tiết ĐK 4 (Sắp Break Res)" not in df_stocks.columns:
        df_stocks["Chi tiết ĐK 4 (Sắp Break Res)"] = "Chưa xuất hiện"

    # Lọc theo bộ chọn điều kiện sidebar
    if "Chỉ ĐK 4" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_near_break"] == True]
    elif "Chỉ ĐK 3" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_sr"] == True]
    elif "Chỉ Điểm Break Res" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Break Res")]
    elif "Chỉ Đáy Hộp Xanh (Tuần & Ngày)" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"].str.contains("Gần Đáy Hộp Xanh", na=False))]
    elif "Chỉ Đáy Hộp Xanh Tuần" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Gần Đáy Hộp Xanh Tuần")]
    elif "Chỉ Đáy Hộp Xanh Ngày" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Gần Đáy Hộp Xanh Ngày")]
    elif "Chỉ ĐK mới" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_new"] == True]
    elif "Chỉ ĐK cũ" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_old"] == True]
    elif "Đạt từ 2 ĐK" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["cond_key"].isin(["all_3", "new_sr", "old_sr", "old_new_near", "new_near", "old_near", "old_new"])]
    elif "Chỉ Cả 3 ĐK" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["cond_key"] == "all_3"]

    # Lọc theo thanh khoản và tìm kiếm
    if min_vol > 0:
        df_stocks = df_stocks[df_stocks["Khối lượng"] >= min_vol]
    if search_sym:
        df_stocks = df_stocks[df_stocks["Mã CP"].str.contains(search_sym)]

    # SẮP XẾP CỔ PHIẾU THEO THỨ TỰ:
    # 1. Thứ hạng điều kiện lọc (1 -> 7)
    # 2. Xếp hạng kỹ thuật: Mua mạnh -> Mua -> Trung tính -> Bán -> Bán mạnh
    # 3. RSI giảm dần
    rank_map = {
        "🟢 Mua mạnh": 1,
        "🟢 Mua": 2,
        "🟡 Trung tính": 3,
        "🔴 Bán": 4,
        "🔴 Bán mạnh": 5
    }
    df_stocks["_rank"] = df_stocks["Xếp hạng kỹ thuật"].map(lambda x: rank_map.get(x, 99))
    df_stocks = df_stocks.sort_values(by=["cond_rank", "_rank", "RSI"], ascending=[True, True, False]).reset_index(drop=True)

    # Thống kê nhanh Metrics
    col1, col2, col3, col4, col5, col6 = st.columns(6)
    with col1:
        st.metric("Tổng Số Cổ Phiếu Đạt", f"{len(df_stocks)} mã")
    with col2:
        br_count = len(df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Break Res")])
        st.metric("🚀 Break Res (ĐK 3)", f"{br_count} mã")
    with col3:
        near_count = len(df_stocks[df_stocks["is_near_break"] == True])
        st.metric("🎯 Sắp Break Res (ĐK 4)", f"{near_count} mã")
    with col4:
        box_count = len(df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"].str.contains("Gần Đáy Hộp Xanh", na=False))])
        st.metric("🟢 Đáy Hộp Xanh (1W/1D)", f"{box_count} mã")
    with col5:
        new_count = len(df_stocks[df_stocks["is_new"] == True])
        st.metric("🔵 ĐK Mới", f"{new_count} mã")
    with col6:
        old_count = len(df_stocks[df_stocks["is_old"] == True])
        st.metric("🟠 ĐK Cũ", f"{old_count} mã")

    st.markdown("---")

    # Thứ tự các cột hiển thị trong bảng
    col_order = [
        "Mã CP",
        "ĐK Lọc",
        "Nến Tháng",
        "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)",
        "Chi tiết ĐK 4 (Sắp Break Res)",
        "Xếp hạng kỹ thuật",
        "Đánh giá MA / Dao động",
        "Xem Biểu đồ TV",
        "Giá (đ)",
        "Thay đổi (%)",
        "Khối lượng",
        "MACD (1W)",
        "Signal (1W)",
        "Histogram (1W)",
        "MACD (1D)",
        "Signal (1D)",
        "Chi tiết Ngày",
        "RSI",
        "Tên Doanh Nghiệp"
    ]

    st.dataframe(
        df_stocks,
        column_order=col_order,
        column_config={
            "Mã CP": st.column_config.TextColumn("Mã CP", width=75),
            "ĐK Lọc": st.column_config.TextColumn("ĐK Lọc", width=160),
            "Nến Tháng": st.column_config.TextColumn("Nến Tháng", width=110),
            "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)": st.column_config.TextColumn("Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)", width=245),
            "Chi tiết ĐK 4 (Sắp Break Res)": st.column_config.TextColumn("Chi tiết ĐK 4 (Sắp Break Res)", width=245),
            "Xếp hạng kỹ thuật": st.column_config.TextColumn("Xếp hạng kỹ thuật", width=125),
            "Đánh giá MA / Dao động": st.column_config.TextColumn("Đánh giá MA / Dao động", width=190),
            "Xem Biểu đồ TV": st.column_config.LinkColumn("TradingView", display_text="📊 Mở TV", width=95),
            "Giá (đ)": st.column_config.NumberColumn("Giá (đ)", format="%d đ", width=90),
            "Thay đổi (%)": st.column_config.NumberColumn("Thay đổi (%)", format="%.2f %%", width=95),
            "Khối lượng": st.column_config.NumberColumn("Khối lượng", format="%d CP", width=105),
            "MACD (1W)": st.column_config.NumberColumn("MACD (1W)", format="%.2f", width=90),
            "Signal (1W)": st.column_config.NumberColumn("Signal (1W)", format="%.2f", width=90),
            "Histogram (1W)": st.column_config.NumberColumn("Histogram (1W)", format="%.2f", width=95),
            "MACD (1D)": st.column_config.NumberColumn("MACD (1D)", format="%.2f", width=90),
            "Signal (1D)": st.column_config.NumberColumn("Signal (1D)", format="%.2f", width=90),
            "Chi tiết Ngày": st.column_config.TextColumn("Chi tiết Ngày", width=180),
            "RSI": st.column_config.NumberColumn("RSI", format="%.2f", width=80),
            "Tên Doanh Nghiệp": st.column_config.TextColumn("Tên Doanh Nghiệp", width=220)
        },
        use_container_width=True,
        hide_index=True
    )

    # Nút mở nhanh biểu đồ dạng grid
    st.markdown("### 🎯 Phím Tắt Mở Trực Tiếp Trên TradingView:")
    ticker_cols = st.columns(8)
    for idx, row in df_stocks.iterrows():
        col_idx = idx % 8
        with ticker_cols[col_idx]:
            sym = row["Mã CP"]
            url = row["Xem Biểu đồ TV"]
            st.link_button(f"📊 {sym}", url, use_container_width=True)

# Tự động refresh nếu được bật
if auto_refresh:
    time.sleep(refresh_rate)
    st.rerun()
