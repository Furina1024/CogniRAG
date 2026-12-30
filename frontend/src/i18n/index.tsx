import {
  createContext,
  useContext,
  useLayoutEffect,
  useState,
  type ReactNode,
} from "react";
import { en } from "./en";
import { zh } from "./zh";

const dictionaries = { en, "zh-CN": zh };
export type Language = keyof typeof dictionaries;
export type Dictionary = typeof en;
const storageKey = "cognirag.language";

function initialLanguage(): Language {
  try {
    return localStorage.getItem(storageKey) === "zh-CN" ? "zh-CN" : "en";
  } catch {
    return "en";
  }
}
const LanguageContext = createContext<{
  language: Language;
  setLanguage: (value: Language) => void;
  t: Dictionary;
} | null>(null);
export function LanguageProvider({ children }: { children: ReactNode }) {
  const [language, setLanguage] = useState(initialLanguage);
  const t = dictionaries[language];
  useLayoutEffect(() => {
    document.documentElement.lang = language;
    document.title = "CogniRAG · " + t.workspace;
    try {
      localStorage.setItem(storageKey, language);
    } catch {
      /* Private windows may block storage. */
    }
  }, [language, t]);
  return (
    <LanguageContext.Provider value={{ language, setLanguage, t }}>
      {children}
    </LanguageContext.Provider>
  );
}

export function useI18n() {
  const context = useContext(LanguageContext);
  if (!context) throw new Error("Missing LanguageProvider");
  return context;
}

export function LanguageSwitch() {
  const { t, language, setLanguage } = useI18n();
  return (
    <div role="group" aria-label={t.language} className="languageSwitch">
      {(["en", "zh-CN"] as const).map((code) => (
        <button
          key={code}
          lang={code}
          aria-pressed={language === code}
          onClick={() => setLanguage(code)}
        >
          {code === "en" ? "EN" : "中文"}
        </button>
      ))}
    </div>
  );
}

// String values supplied by future adapters may extend the known enums.
export function label(dict: Record<string, string>, key: string) {
  return Object.hasOwn(dict, key) ? dict[key] : key.replaceAll("_", " ");
}
export function errorMessage(t: Dictionary, code?: string) {
  return code && Object.hasOwn(t.error, code)
    ? t.error[code as keyof Dictionary["error"]]
    : t.error.REQUEST;
}
export function sessionTitle(t: Dictionary, value: string) {
  return value === en.untitled ? t.untitled : value;
}
export const untitled = en.untitled;
export function dimensionLabel(t: Dictionary, value: string) {
  const key = (Object.keys(en.dims) as Array<keyof Dictionary["dims"]>).find(
    (k) => k.toLowerCase() === value.toLowerCase() || zh.dims[k] === value,
  );
  return key ? t.dims[key] : value;
}
