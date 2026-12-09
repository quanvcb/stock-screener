@echo off
chcp 65001 >nul
echo ===================================================================================
echo   HỆ THỐNG LỌC CỔ PHIẾU REALTIME TRADINGVIEW (HOSE - ĐA KHUNG & ĐA CHỈ BÁO)
echo   Tiêu chí:
echo   - ĐK 1 (Cũ): Tuần MACD Xanh cắt lên Signal Cam.
echo   - ĐK 2 (Mới): Tuần MACD Xanh > Cam hướng lên, Hist đổi màu.
echo                 Ngày Hist đổi màu, MACD Xanh hướng lên Cam.
echo   - ĐK 3 (MỚI): Volume-Trend Order Block Engine + SR Breaks and Resets
echo                 (Tìm các cổ phiếu theo Ngày đang ở điểm Break Res bứt phá kháng cự)
echo   - ĐK 4 (SẮP BREAK RES): Cảnh báo sớm cổ phiếu đang nén lực trong/sát Hộp Đỏ (<= 3%%),
echo                           Tuần & Ngày xanh, MACD > Signal (1W & 1D), Mua >= 55-60%%.
echo   - ĐK 5 (SẮP BÙNG NỔ): Như Gần Đáy Hộp Xanh (1W/1D), không giới hạn mức tăng giá
echo                         từ đáy hộp và Vol hôm nay > 2x bình quân 10 phiên liền trước.
echo   - ĐK 6 (TINH LỌC ^>3P): (6A) Nến xanh ^>= 2%% + Hist 4C (Đỏ đậm -^> Đỏ nhạt) + BB Squeeze (25%% hẹp 120p),
echo                           HOẶC (6B) Supertrend(10,3) đảo chiều tăng + Nến xanh + Vol ^>= 1.5x TB20.
echo ===================================================================================
echo.
echo [1] Chạy Web Dashboard trực tuyến (Giao diện Web Streamlit)
echo [2] Quét nhanh trên màn hình Console (Lưu kết quả ra CSV)
echo.
set /p opt="Vui lòng chọn [1 hoặc 2]: "

if "%opt%"=="1" (
    echo.
    echo Đang khởi động Web Dashboard trên trình duyệt...
    streamlit run tv_dashboard_web.py
) else (
    echo.
    echo Đang quét dữ liệu từ TradingView & DChart...
    python tv_screener_realtime.py
    pause
)
