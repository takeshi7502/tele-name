#!/bin/bash
set -e

SERVICE_NAME="telename"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

echo "======================================"
echo "   🔄 Telename - Systemd Deploy"
echo "======================================"

# Kiểm tra file service đã ở /etc/systemd/... chưa
if [ ! -f "$SERVICE_FILE" ]; then
    echo "⚠️  Service file chưa có ở $SERVICE_FILE"

    if [ -f "./${SERVICE_NAME}.service" ]; then
        echo "👉 Tìm thấy ./telename.service, copy vào /etc/systemd/system/"
        sudo cp "./${SERVICE_NAME}.service" "$SERVICE_FILE"
    else
        echo "❌ Không tìm thấy ./telename.service trong thư mục hiện tại."
        echo "   Hãy tạo hoặc copy file service vào đây trước."
        exit 1
    fi
fi

# Cho phép telename.py chạy (đề phòng)
chmod +x telename.py 2>/dev/null || true

echo "🔧 Reload systemd daemon..."
sudo systemctl daemon-reload

echo "🚀 Restart service ${SERVICE_NAME}..."
sudo systemctl restart "$SERVICE_NAME"

echo "📝 Trạng thái service:"
sudo systemctl status "$SERVICE_NAME" --no-pager || true

echo ""
echo "📡 Log realtime (ấn Ctrl+C để thoát):"
sudo journalctl -u "$SERVICE_NAME" -f
