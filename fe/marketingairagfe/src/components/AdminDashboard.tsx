import React, { useState, useEffect } from "react";
import axios from "axios";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import "./AdminDashboard.css";

interface CostSummary {
  day_utc: string;
  total_usd: number;
}

interface TopComponent {
  component: string;
  total_usd: number;
}

const API_BASE_URL = "http://localhost:8000";

const AdminDashboard: React.FC = () => {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [dailyCost, setDailyCost] = useState<CostSummary | null>(null);
  const [topComponents, setTopComponents] = useState<TopComponent[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!user) {
      navigate("/login");
      return;
    }

    const fetchData = async () => {
      try {
        const [costRes, topRes] = await Promise.all([
          axios.get(`${API_BASE_URL}/v1/cost/daily`),
          axios.get(`${API_BASE_URL}/v1/cost/top-components?limit=8`),
        ]);
        setDailyCost(costRes.data);
        setTopComponents(topRes.data.top || []);
      } catch (err) {
        setError("Không thể tải dữ liệu từ server");
        console.error(err);
      } finally {
        setLoading(false);
      }
    };

    fetchData();
  }, [user, navigate]);

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  if (!user || user.role !== "admin") {
    return (
      <div className="unauthorized">Bạn không có quyền truy cập trang này</div>
    );
  }

  return (
    <div className="admin-container">
      <header className="admin-header">
        <div className="header-content">
          <h1>Admin Dashboard</h1>
          <div className="user-info">
            <span>
              Xin chào, <strong>{user.name}</strong>
            </span>
            <button onClick={handleLogout} className="logout-btn">
              Đăng xuất
            </button>
          </div>
        </div>
      </header>

      <div className="admin-content">
        <div className="welcome-card">
          <h2>Chào mừng đến Admin Dashboard</h2>
          <p>Quản lý chi phí và hiệu suất của hệ thống Marketing RAG Agent</p>
        </div>

        {error && <div className="error-message">{error}</div>}

        {loading ? (
          <div className="loading">Đang tải dữ liệu...</div>
        ) : (
          <>
            <div className="stats-grid">
              <div className="stat-card">
                <div className="stat-label">Ngày</div>
                <div className="stat-value">
                  {dailyCost
                    ? new Date(dailyCost.day_utc).toLocaleDateString("vi-VN")
                    : "N/A"}
                </div>
              </div>

              <div className="stat-card highlight">
                <div className="stat-label">Chi phí hôm nay</div>
                <div className="stat-value">
                  ${dailyCost?.total_usd.toFixed(6)} USD
                </div>
              </div>
            </div>

            <div className="dashboard-section">
              <h2>Top 8 Thành phần chi phí cao nhất</h2>
              {topComponents.length > 0 ? (
                <div className="cost-table">
                  <table>
                    <thead>
                      <tr>
                        <th>Thành phần</th>
                        <th>Chi phí (USD)</th>
                        <th>Tỷ lệ</th>
                      </tr>
                    </thead>
                    <tbody>
                      {topComponents.map((comp, idx) => {
                        const total = topComponents.reduce(
                          (a, b) => a + b.total_usd,
                          0,
                        );
                        const percentage =
                          total > 0
                            ? ((comp.total_usd / total) * 100).toFixed(1)
                            : "0.0";
                        return (
                          <tr key={idx}>
                            <td>{comp.component}</td>
                            <td className="cost-value">
                              ${comp.total_usd.toFixed(6)}
                            </td>
                            <td>
                              <div className="progress-bar">
                                <div
                                  className="progress-fill"
                                  style={{ width: `${percentage}%` }}
                                ></div>
                                <span>{percentage}%</span>
                              </div>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="no-data">Chưa có dữ liệu chi phí</p>
              )}
            </div>

            <div className="dashboard-section">
              <h2>Thông tin tài khoản</h2>
              <div className="account-info">
                <div className="info-row">
                  <span className="info-label">User ID:</span>
                  <span className="info-value">{user.user_id}</span>
                </div>
                <div className="info-row">
                  <span className="info-label">Email:</span>
                  <span className="info-value">{user.email}</span>
                </div>
                <div className="info-row">
                  <span className="info-label">Vai trò:</span>
                  <span className="info-value">
                    <span className="role-badge admin">Admin</span>
                  </span>
                </div>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
};

export default AdminDashboard;
