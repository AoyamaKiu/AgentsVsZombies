// Minimal self-contained JSON parser and serializer (zero external dependencies).
// License: GPL-3.0 (see cpp/LICENSE).

#ifndef AGENT_PVZ_JSON_MINI_H_
#define AGENT_PVZ_JSON_MINI_H_

#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>
#include <string_view>
#include <vector>

namespace agent_pvz::json {

enum class Type { Null, Bool, Number, String, Array, Object };

struct Value {
    Type type = Type::Null;
    bool bool_val = false;
    double num_val = 0.0;
    std::string str_val;
    std::vector<Value> arr_val;
    std::map<std::string, Value> obj_val;

    bool is_null() const { return type == Type::Null; }
    bool is_bool() const { return type == Type::Bool; }
    bool is_number() const { return type == Type::Number; }
    bool is_string() const { return type == Type::String; }
    bool is_array() const { return type == Type::Array; }
    bool is_object() const { return type == Type::Object; }

    const Value* get(const std::string& key) const {
        if (type != Type::Object)
            return nullptr;
        auto it = obj_val.find(key);
        return it == obj_val.end() ? nullptr : &it->second;
    }

    int as_int(int fallback = 0) const {
        if (type != Type::Number)
            return fallback;
        return static_cast<int>(std::llround(num_val));
    }

    double as_double(double fallback = 0.0) const {
        return type == Type::Number ? num_val : fallback;
    }

    bool as_bool(bool fallback = false) const {
        return type == Type::Bool ? bool_val : fallback;
    }

    std::string as_string(const std::string& fallback = "") const {
        return type == Type::String ? str_val : fallback;
    }
};

class Parser {
public:
    explicit Parser(std::string_view input) : s_(input), pos_(0) {}

    bool parse(Value& out, std::string& err) {
        skip_ws();
        if (!parse_value(out, err))
            return false;
        skip_ws();
        if (pos_ != s_.size()) {
            err = "trailing characters at offset " + std::to_string(pos_);
            return false;
        }
        return true;
    }

private:
    std::string_view s_;
    size_t pos_;

    void skip_ws() {
        while (pos_ < s_.size() &&
               (s_[pos_] == ' ' || s_[pos_] == '\t' || s_[pos_] == '\r' || s_[pos_] == '\n')) {
            ++pos_;
        }
    }

    bool parse_value(Value& out, std::string& err) {
        skip_ws();
        if (pos_ >= s_.size()) {
            err = "unexpected end of input";
            return false;
        }
        char c = s_[pos_];
        if (c == 'n') return parse_literal("null", Value{}, out, err);
        if (c == 't') {
            Value v;
            v.type = Type::Bool;
            v.bool_val = true;
            return parse_literal("true", v, out, err);
        }
        if (c == 'f') {
            Value v;
            v.type = Type::Bool;
            v.bool_val = false;
            return parse_literal("false", v, out, err);
        }
        if (c == '"') {
            out = Value{};
            out.type = Type::String;
            return parse_string(out.str_val, err);
        }
        if (c == '[') return parse_array(out, err);
        if (c == '{') return parse_object(out, err);
        if (c == '-' || (c >= '0' && c <= '9')) return parse_number(out, err);
        err = std::string("unexpected char '") + c + "' at offset " + std::to_string(pos_);
        return false;
    }

    bool parse_literal(std::string_view lit, const Value& val, Value& out, std::string& err) {
        if (s_.substr(pos_, lit.size()) != lit) {
            err = "expected " + std::string(lit) + " at offset " + std::to_string(pos_);
            return false;
        }
        pos_ += lit.size();
        out = val;
        return true;
    }

    static void append_utf8(std::string& dst, uint32_t cp) {
        if (cp < 0x80) {
            dst.push_back(static_cast<char>(cp));
        } else if (cp < 0x800) {
            dst.push_back(static_cast<char>(0xC0 | (cp >> 6)));
            dst.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else if (cp < 0x10000) {
            dst.push_back(static_cast<char>(0xE0 | (cp >> 12)));
            dst.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            dst.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else {
            dst.push_back(static_cast<char>(0xF0 | (cp >> 18)));
            dst.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
            dst.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            dst.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        }
    }

    bool parse_hex4(uint32_t& out) {
        if (pos_ + 4 > s_.size())
            return false;
        out = 0;
        for (int i = 0; i < 4; ++i) {
            char c = s_[pos_++];
            out <<= 4;
            if (c >= '0' && c <= '9') out |= static_cast<uint32_t>(c - '0');
            else if (c >= 'a' && c <= 'f') out |= static_cast<uint32_t>(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') out |= static_cast<uint32_t>(c - 'A' + 10);
            else return false;
        }
        return true;
    }

    bool parse_string(std::string& out, std::string& err) {
        if (pos_ >= s_.size() || s_[pos_] != '"') {
            err = "expected '\"'";
            return false;
        }
        ++pos_;
        out.clear();
        while (pos_ < s_.size()) {
            char c = s_[pos_++];
            if (c == '"') return true;
            if (c == '\\') {
                if (pos_ >= s_.size()) {
                    err = "unterminated escape sequence";
                    return false;
                }
                char esc = s_[pos_++];
                switch (esc) {
                case '"': out.push_back('"'); break;
                case '\\': out.push_back('\\'); break;
                case '/': out.push_back('/'); break;
                case 'b': out.push_back('\b'); break;
                case 'f': out.push_back('\f'); break;
                case 'n': out.push_back('\n'); break;
                case 'r': out.push_back('\r'); break;
                case 't': out.push_back('\t'); break;
                case 'u': {
                    uint32_t cp = 0;
                    if (!parse_hex4(cp)) {
                        err = "invalid \\u escape";
                        return false;
                    }
                    if (cp >= 0xD800 && cp <= 0xDBFF &&
                        pos_ + 2 <= s_.size() && s_[pos_] == '\\' && s_[pos_ + 1] == 'u') {
                        pos_ += 2;
                        uint32_t low = 0;
                        if (!parse_hex4(low) || low < 0xDC00 || low > 0xDFFF) {
                            err = "invalid UTF-16 surrogate pair";
                            return false;
                        }
                        cp = 0x10000 + (((cp - 0xD800) << 10) | (low - 0xDC00));
                    }
                    append_utf8(out, cp);
                    break;
                }
                default:
                    err = std::string("unknown escape \\") + esc;
                    return false;
                }
            } else {
                out.push_back(c);
            }
        }
        err = "unterminated string";
        return false;
    }

    bool parse_number(Value& out, std::string& err) {
        size_t start = pos_;
        if (s_[pos_] == '-') ++pos_;
        if (pos_ >= s_.size() || !std::isdigit(static_cast<unsigned char>(s_[pos_]))) {
            err = "invalid number at offset " + std::to_string(start);
            return false;
        }
        if (s_[pos_] == '0') {
            ++pos_;
        } else {
            while (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) ++pos_;
        }
        if (pos_ < s_.size() && s_[pos_] == '.') {
            ++pos_;
            if (pos_ >= s_.size() || !std::isdigit(static_cast<unsigned char>(s_[pos_]))) {
                err = "invalid fractional part";
                return false;
            }
            while (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) ++pos_;
        }
        if (pos_ < s_.size() && (s_[pos_] == 'e' || s_[pos_] == 'E')) {
            ++pos_;
            if (pos_ < s_.size() && (s_[pos_] == '+' || s_[pos_] == '-')) ++pos_;
            if (pos_ >= s_.size() || !std::isdigit(static_cast<unsigned char>(s_[pos_]))) {
                err = "invalid exponent";
                return false;
            }
            while (pos_ < s_.size() && std::isdigit(static_cast<unsigned char>(s_[pos_]))) ++pos_;
        }
        std::string token(s_.substr(start, pos_ - start));
        char* endp = nullptr;
        double v = std::strtod(token.c_str(), &endp);
        if (!endp || *endp != '\0') {
            err = "failed to parse number: " + token;
            return false;
        }
        out = Value{};
        out.type = Type::Number;
        out.num_val = v;
        return true;
    }

    bool parse_array(Value& out, std::string& err) {
        ++pos_; // skip '['
        out = Value{};
        out.type = Type::Array;
        skip_ws();
        if (pos_ < s_.size() && s_[pos_] == ']') {
            ++pos_;
            return true;
        }
        while (pos_ < s_.size()) {
            Value elem;
            if (!parse_value(elem, err))
                return false;
            out.arr_val.push_back(std::move(elem));
            skip_ws();
            if (pos_ < s_.size() && s_[pos_] == ',') {
                ++pos_;
                continue;
            }
            if (pos_ < s_.size() && s_[pos_] == ']') {
                ++pos_;
                return true;
            }
            err = "expected ',' or ']' in array";
            return false;
        }
        err = "unterminated array";
        return false;
    }

    bool parse_object(Value& out, std::string& err) {
        ++pos_; // skip '{'
        out = Value{};
        out.type = Type::Object;
        skip_ws();
        if (pos_ < s_.size() && s_[pos_] == '}') {
            ++pos_;
            return true;
        }
        while (pos_ < s_.size()) {
            skip_ws();
            std::string key;
            if (!parse_string(key, err))
                return false;
            skip_ws();
            if (pos_ >= s_.size() || s_[pos_] != ':') {
                err = "expected ':' after object key";
                return false;
            }
            ++pos_;
            Value val;
            if (!parse_value(val, err))
                return false;
            out.obj_val[std::move(key)] = std::move(val);
            skip_ws();
            if (pos_ < s_.size() && s_[pos_] == ',') {
                ++pos_;
                continue;
            }
            if (pos_ < s_.size() && s_[pos_] == '}') {
                ++pos_;
                return true;
            }
            err = "expected ',' or '}' in object";
            return false;
        }
        err = "unterminated object";
        return false;
    }
};

inline bool Parse(std::string_view input, Value& out, std::string& err) {
    Parser p(input);
    return p.parse(out, err);
}

inline std::string EscapeString(std::string_view input) {
    std::string out;
    out.reserve(input.size() + 2);
    out.push_back('"');
    for (unsigned char c : input) {
        switch (c) {
        case '"': out += "\\\""; break;
        case '\\': out += "\\\\"; break;
        case '\b': out += "\\b"; break;
        case '\f': out += "\\f"; break;
        case '\n': out += "\\n"; break;
        case '\r': out += "\\r"; break;
        case '\t': out += "\\t"; break;
        default:
            if (c < 0x20) {
                char buf[8];
                std::snprintf(buf, sizeof(buf), "\\u%04x", c);
                out += buf;
            } else {
                out.push_back(static_cast<char>(c));
            }
            break;
        }
    }
    out.push_back('"');
    return out;
}

} // namespace agent_pvz::json

#endif // AGENT_PVZ_JSON_MINI_H_
