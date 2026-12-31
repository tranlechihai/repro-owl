using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace ReproOwl
{
    /// <summary>Just enough JSON for protocol v1, so the package brings no dependency into the game.</summary>
    public static class Json
    {
        public static string Write(object value)
        {
            var text = new StringBuilder(512);
            Put(text, value);
            return text.ToString();
        }

        private static void Put(StringBuilder o, object v)
        {
            switch (v)
            {
                case null: o.Append("null"); break;
                case string s: Quote(o, s); break;
                case bool b: o.Append(b ? "true" : "false"); break;
                case float f: o.Append(float.IsNaN(f) || float.IsInfinity(f) ? "null" : f.ToString("0.####", CultureInfo.InvariantCulture)); break;
                case double d: o.Append(double.IsNaN(d) || double.IsInfinity(d) ? "null" : d.ToString("0.######", CultureInfo.InvariantCulture)); break;
                case IDictionary map:
                    o.Append('{');
                    bool first = true;
                    foreach (DictionaryEntry e in map)
                    {
                        if (!first) o.Append(',');
                        first = false;
                        Quote(o, Convert.ToString(e.Key, CultureInfo.InvariantCulture));
                        o.Append(':');
                        Put(o, e.Value);
                    }
                    o.Append('}');
                    break;
                case IEnumerable list:
                    o.Append('[');
                    bool head = true;
                    foreach (object item in list) { if (!head) o.Append(','); head = false; Put(o, item); }
                    o.Append(']');
                    break;
                case Enum e: Quote(o, e.ToString()); break;
                case IFormattable n: o.Append(n.ToString(null, CultureInfo.InvariantCulture)); break;
                default: Quote(o, v.ToString()); break;
            }
        }

        private static void Quote(StringBuilder o, string s)
        {
            o.Append('"');
            foreach (char c in s)
                switch (c)
                {
                    case '"': o.Append("\\\""); break;
                    case '\\': o.Append("\\\\"); break;
                    case '\n': o.Append("\\n"); break;
                    case '\r': o.Append("\\r"); break;
                    case '\t': o.Append("\\t"); break;
                    default: if (c < ' ') o.Append("\\u").Append(((int)c).ToString("x4")); else o.Append(c); break;
                }
            o.Append('"');
        }

        /// <summary>Objects come back as Dictionary, arrays as List, numbers as double. Throws FormatException on bad input.</summary>
        public static object Read(string text)
        {
            int at = 0;
            object value = Value(text, ref at, 0);
            Space(text, ref at);
            if (at != text.Length) throw new FormatException("Trailing data at " + at);
            return value;
        }

        private static void Space(string s, ref int i) { while (i < s.Length && char.IsWhiteSpace(s[i])) i++; }

        private static object Value(string s, ref int i, int depth)
        {
            if (depth > 32) throw new FormatException("Too deep");
            Space(s, ref i);
            if (i >= s.Length) throw new FormatException("Unexpected end");
            char c = s[i];
            if (c == '{')
            {
                var map = new Dictionary<string, object>();
                i++;
                Space(s, ref i);
                if (i < s.Length && s[i] == '}') { i++; return map; }
                while (true)
                {
                    Space(s, ref i);
                    string key = Text(s, ref i);
                    Space(s, ref i);
                    Expect(s, ref i, ':');
                    map[key] = Value(s, ref i, depth + 1);
                    Space(s, ref i);
                    if (i < s.Length && s[i] == ',') { i++; continue; }
                    Expect(s, ref i, '}');
                    return map;
                }
            }
            if (c == '[')
            {
                var list = new List<object>();
                i++;
                Space(s, ref i);
                if (i < s.Length && s[i] == ']') { i++; return list; }
                while (true)
                {
                    list.Add(Value(s, ref i, depth + 1));
                    Space(s, ref i);
                    if (i < s.Length && s[i] == ',') { i++; continue; }
                    Expect(s, ref i, ']');
                    return list;
                }
            }
            if (c == '"') return Text(s, ref i);
            if (Word(s, ref i, "true")) return true;
            if (Word(s, ref i, "false")) return false;
            if (Word(s, ref i, "null")) return null;
            int start = i;
            while (i < s.Length && "+-0123456789.eE".IndexOf(s[i]) >= 0) i++;
            if (i > start && double.TryParse(s.Substring(start, i - start), NumberStyles.Float, CultureInfo.InvariantCulture, out double number)) return number;
            throw new FormatException("Bad value at " + start);
        }

        private static bool Word(string s, ref int i, string word)
        {
            if (string.CompareOrdinal(s, i, word, 0, word.Length) != 0) return false;
            i += word.Length;
            return true;
        }

        private static void Expect(string s, ref int i, char c)
        {
            if (i >= s.Length || s[i] != c) throw new FormatException("Expected " + c + " at " + i);
            i++;
        }

        private static string Text(string s, ref int i)
        {
            Expect(s, ref i, '"');
            var o = new StringBuilder();
            while (i < s.Length)
            {
                char c = s[i++];
                if (c == '"') return o.ToString();
                if (c != '\\') { o.Append(c); continue; }
                if (i >= s.Length) break;
                c = s[i++];
                switch (c)
                {
                    case 'n': o.Append('\n'); break;
                    case 't': o.Append('\t'); break;
                    case 'r': o.Append('\r'); break;
                    case 'b': o.Append('\b'); break;
                    case 'f': o.Append('\f'); break;
                    case 'u':
                        if (i + 4 > s.Length) throw new FormatException("Bad escape");
                        o.Append((char)int.Parse(s.Substring(i, 4), NumberStyles.HexNumber, CultureInfo.InvariantCulture));
                        i += 4;
                        break;
                    default: o.Append(c); break;
                }
            }
            throw new FormatException("Unterminated string");
        }
    }
}
