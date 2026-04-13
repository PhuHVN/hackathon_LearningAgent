import React, { useState, useRef, useEffect } from "react";
import axios from "axios";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import "./CustomerChat.css";

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: Date;
  formattedContent?: React.ReactNode;
}

interface FormattedSection {
  title?: string;
  summary?: string;
  details?: string[];
  note?: string;
  sources?: string[];
}

interface ChatResponse {
  track: string;
  kb_focus: string;
  compare_mode: string;
  compare_mode_active: boolean;
  kb_collections_used: string[];
  kb_route_reason: string;
  llm_provider: string;
  llm_detail: string;
  answer: string;
  citations: Array<any>;
  request_id: string;
  cost_per_answer_usd: number;
  budget_warning: string | null;
}

const API_BASE_URL = "http://localhost:8000";

// Helper function to parse and format RAG response
const parseFormattedResponse = (text: string): React.ReactNode => {
  // Parse sections with better regex matching
  const sections: Record<string, string> = {};

  // Match **Section**: content pattern, handling multi-line content
  const sectionRegex = /\*\*([^*]+)\*\*:\s*([\s\S]*?)(?=\*\*[^*]+\*\*:|$)/g;

  let match;
  while ((match = sectionRegex.exec(text)) !== null) {
    const sectionName = match[1].trim();
    const content = match[2].trim();
    sections[sectionName] = content;
  }

  // Helper to split content items (bullet points, numbered items, or paragraphs)
  const parseItems = (content: string): string[] => {
    return content
      .split(/\n(?=\*\s+|\d+\.\s+|•\s+|-\s+)/)
      .map((item) =>
        item
          .replace(/^[*•\-]\s+/, "")
          .replace(/^\d+\.\s+/, "")
          .trim(),
      )
      .filter(Boolean);
  };

  return (
    <div className="formatted-response">
      {/* Title */}
      {sections["Tiêu đề"] && (
        <div className="response-section title-section">
          <h3 className="section-title">📌 {sections["Tiêu đề"]}</h3>
        </div>
      )}

      {/* Summary */}
      {sections["Tóm tắt"] && (
        <div className="response-section summary-section">
          <h4 className="section-label">📝 Tóm tắt:</h4>
          <p className="section-summary">{sections["Tóm tắt"]}</p>
        </div>
      )}

      {/* Details */}
      {sections["Chi tiết"] && (
        <div className="response-section details-section">
          <h4 className="section-label">📋 Chi tiết:</h4>
          <div className="section-details">
            {parseItems(sections["Chi tiết"]).map((item, idx) => (
              <div key={idx} className="detail-item">
                {item}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Notes */}
      {sections["Ghi chú"] && (
        <div className="response-section notes-section">
          <h4 className="section-label">⚠️ Ghi chú:</h4>
          <div className="section-notes">
            {parseItems(sections["Ghi chú"]).map((note, idx) => (
              <div key={idx} className="note-item">
                {note}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Sources */}
      {sections["Nguồn dữ liệu"] && (
        <div className="response-section sources-section">
          <h4 className="section-label">📚 Nguồn dữ liệu:</h4>
          <ul className="section-sources">
            {parseItems(sections["Nguồn dữ liệu"]).map((source, idx) => (
              <li key={idx} className="source-item">
                {source}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
};

const CustomerChat: React.FC = () => {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!user) {
      navigate("/login");
      return;
    }
    scrollToBottom();
  }, [user, navigate, messages]);

  const scrollToBottom = () => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  };

  const handleSendMessage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim() || loading) return;

    // Add user message
    const userMessage: Message = {
      id: `${Date.now()}_user`,
      role: "user",
      content: input,
      timestamp: new Date(),
    };
    setMessages((prev) => [...prev, userMessage]);
    setInput("");
    setError("");
    setLoading(true);

    try {
      const response = await axios.post<ChatResponse>(
        `${API_BASE_URL}/v1/chat`,
        {
          message: input,
          kb_focus: "auto",
          session_id: user?.user_id,
          user_id: user?.user_id,
        },
      );

      const assistantMessage: Message = {
        id: response.data.request_id,
        role: "assistant",
        content: response.data.answer,
        timestamp: new Date(),
        formattedContent: parseFormattedResponse(response.data.answer),
      };
      setMessages((prev) => [...prev, assistantMessage]);
    } catch (err) {
      setError("Không thể gửi tin nhắn. Vui lòng thử lại.");
      console.error(err);
    } finally {
      setLoading(false);
    }
  };

  const handleLogout = () => {
    logout();
    navigate("/login");
  };

  if (!user) {
    return <div className="unauthorized">Bạn cần đăng nhập</div>;
  }

  return (
    <div className="chat-container">
      <header className="chat-header">
        <div className="header-content">
          <div>
            <h1>Marketing RAG Chatbox</h1>
            <p className="header-subtitle">
              Hỏi về chiến dịch marketing, khách hàng, và doanh số bán hàng
            </p>
          </div>
          <div className="user-section">
            <div className="user-info">
              <div className="user-avatar">{user.name.charAt(0)}</div>
              <div className="user-details">
                <div className="user-name">{user.name}</div>
                <div className="user-role">{user.role}</div>
              </div>
            </div>
            <button onClick={handleLogout} className="logout-btn">
              Đăng xuất
            </button>
          </div>
        </div>
      </header>

      <div className="chat-content">
        <div className="messages-container">
          {messages.length === 0 ? (
            <div className="welcome-section">
              <div className="welcome-icon">💬</div>
              <h2>Xin chào, {user.name.split(" ").pop()}!</h2>
              <p>Đây là AIAgent Marketing RAG - trợ lí ảo thông minh của bạn</p>
              <div className="suggestions">
                <h3>Bạn có thể hỏi về:</h3>
                <ul>
                  <li>📊 Hiệu suất các chiến dịch marketing</li>
                  <li>💰 Doanh số bán hàng và dự báo</li>
                  <li>👥 Phân tích khách hàng và feedback</li>
                  <li>🎯 Chiến lược và khuyến nghị marketing</li>
                </ul>
              </div>
            </div>
          ) : (
            messages.map((msg) => (
              <div key={msg.id} className={`message ${msg.role}`}>
                <div className="message-content">
                  {msg.role === "user" ? (
                    <span>{msg.content}</span>
                  ) : (
                    <div className="assistant-message">
                      {msg.formattedContent || <p>{msg.content}</p>}
                    </div>
                  )}
                </div>
                <div className="message-time">
                  {msg.timestamp.toLocaleTimeString("vi-VN", {
                    hour: "2-digit",
                    minute: "2-digit",
                  })}
                </div>
              </div>
            ))
          )}
          {loading && (
            <div className="message assistant loading-message">
              <div className="message-content">
                <div className="typing-indicator">
                  <span></span>
                  <span></span>
                  <span></span>
                </div>
              </div>
            </div>
          )}
          <div ref={messagesEndRef}></div>
        </div>

        {error && <div className="error-message">{error}</div>}

        <form onSubmit={handleSendMessage} className="input-section">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Nhập câu hỏi của bạn..."
            disabled={loading}
            className="chat-input"
          />
          <button
            type="submit"
            disabled={loading || !input.trim()}
            className="send-btn"
          >
            {loading ? "⏳" : "📤"}
          </button>
        </form>
      </div>
    </div>
  );
};

export default CustomerChat;
