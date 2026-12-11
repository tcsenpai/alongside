import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "@shared/locales/en.json";
import es from "@shared/locales/es.json";
import it from "@shared/locales/it.json";

export const LANGS = { en: "English", it: "Italiano", es: "Español" } as const;
const stored = localStorage.getItem("cc.lang");
const guess = (navigator.language || "en").slice(0, 2);
i18n.use(initReactI18next).init({
  resources: { en: { translation: en }, it: { translation: it }, es: { translation: es } },
  lng: stored ?? (guess in LANGS ? guess : "en"), fallbackLng: "en", interpolation: { escapeValue: false },
});
i18n.on("languageChanged", (l) => { localStorage.setItem("cc.lang", l); document.documentElement.lang = l; });
document.documentElement.lang = i18n.language;
export default i18n;
