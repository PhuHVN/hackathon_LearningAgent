import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import "./Login.css";

// Tài khoản mẫu
const SAMPLE_USERS = {
  "admin@example.com": {
    password: "admin123",
    user_id: "admin_001",
    role: "admin" as const,
    name: "Admin Manager",
  },
  "employee@example.com": {
    password: "employee123",
    user_id: "emp_001",
    role: "employee" as const,
    name: "John Employee",
  },
  "customer@example.com": {
    password: "customer123",
    user_id: "cust_001",
    role: "customer" as const,
    name: "Jane Customer",
  },
};

const Login: React.FC = () => {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const navigate = useNavigate();
  const { login } = useAuth();

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError("");
    setLoading(true);

    // Simulate delay
    await new Promise((resolve) => setTimeout(resolve, 500));

    const user = SAMPLE_USERS[email as keyof typeof SAMPLE_USERS];
    if (user && user.password === password) {
      login({
        user_id: user.user_id,
        email,
        role: user.role,
        name: user.name,
        token: `token_${user.user_id}_${Date.now()}`,
      });

      if (user.role === "admin") {
        navigate("/admin");
      } else {
        navigate("/chat");
      }
    } else {
      setError("Email hoặc mật khẩu không chính xác");
      setLoading(false);
    }
  };

  const handleDemoLogin = (demoEmail: string, demoPassword: string) => {
    setEmail(demoEmail);
    setPassword(demoPassword);
  };

  return (
    <div className="login-container">
      <div className="login-box">
        <h1>Marketing RAG Agent</h1>
        <p className="subtitle">Đăng nhập vào hệ thống</p>

        {error && <div className="error-message">{error}</div>}

        <form onSubmit={handleSubmit}>
          <div className="form-group">
            <label htmlFor="email">Email</label>
            <input
              id="email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="Nhập email"
              required
            />
          </div>

          <div className="form-group">
            <label htmlFor="password">Mật khẩu</label>
            <input
              id="password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Nhập mật khẩu"
              required
            />
          </div>

          <button type="submit" disabled={loading} className="login-btn">
            {loading ? "Đang đăng nhập..." : "Đăng nhập"}
          </button>
        </form>

        <div className="divider">Tài khoản mẫu</div>

        <div className="demo-accounts">
          <button
            type="button"
            className="demo-btn admin"
            onClick={() => handleDemoLogin("admin@example.com", "admin123")}
          >
            <strong>👨‍💼 Admin</strong>
            <small>admin@example.com</small>
            <span className="pwd-hint">admin123</span>
          </button>

          <button
            type="button"
            className="demo-btn employee"
            onClick={() =>
              handleDemoLogin("employee@example.com", "employee123")
            }
          >
            <strong>👔 Employee</strong>
            <small>employee@example.com</small>
            <span className="pwd-hint">employee123</span>
          </button>

          <button
            type="button"
            className="demo-btn customer"
            onClick={() =>
              handleDemoLogin("customer@example.com", "customer123")
            }
          >
            <strong>👤 Customer</strong>
            <small>customer@example.com</small>
            <span className="pwd-hint">customer123</span>
          </button>
        </div>
      </div>
    </div>
  );
};

export default Login;
