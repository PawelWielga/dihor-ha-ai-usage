# Dihor AI Usage

PL: Integracja Home Assistant (HACS), która pokazuje wykorzystanie subskrypcji **Claude** (Pro / Max) i **Codex** (ChatGPT Plus / Pro): limity 5h, tygodniowe, per model i extra usage, wraz z czasem resetu.

EN: A Home Assistant (HACS) integration that shows **Claude** (Pro / Max) and **Codex** (ChatGPT Plus / Pro) subscription usage: 5-hour, weekly, per-model and extra-usage limits, with their reset times.

Do wyświetlania użyj karty `custom:dihor-ai-usage-card` z [dihor-glass-cards](https://github.com/PawelWielga/dihor-glass-cards). / Display it with `custom:dihor-ai-usage-card` from [dihor-glass-cards](https://github.com/PawelWielga/dihor-glass-cards).

## Instalacja / Installation

PL:
1. HACS → menu ⋮ → *Custom repositories* → `https://github.com/PawelWielga/dihor-ha-ai-usage`, kategoria **Integration**.
2. Zainstaluj **Dihor AI Usage** i zrestartuj Home Assistant.
3. `Ustawienia → Urządzenia i usługi → Dodaj integrację → Dihor AI Usage`.
4. Wybierz **Claude** albo **Codex** i zaloguj się (poniżej). Dla drugiej subskrypcji dodaj integrację jeszcze raz.

EN:
1. HACS → ⋮ menu → *Custom repositories* → `https://github.com/PawelWielga/dihor-ha-ai-usage`, category **Integration**.
2. Install **Dihor AI Usage** and restart Home Assistant.
3. `Settings → Devices & services → Add integration → Dihor AI Usage`.
4. Pick **Claude** or **Codex** and log in (see below). Add the integration again for the other subscription.

### Claude

PL: Otwórz link z formularza, zatwierdź dostęp i wklej cały kod (razem z częścią po `#`). Integracja prosi tylko o zakres `user:profile` (odczyt).

EN: Open the link from the form, authorize, and paste the whole code (including the part after `#`). Only the read-only `user:profile` scope is requested.

### Codex

PL: Otwórz `https://auth.openai.com/codex/device`, zaloguj się kontem ChatGPT, wpisz kod pokazany w formularzu i kliknij *Zatwierdź*. Jeśli strona zgłasza, że logowanie urządzeń jest wyłączone, włącz je w ustawieniach bezpieczeństwa ChatGPT.

EN: Open `https://auth.openai.com/codex/device`, sign in with ChatGPT, enter the code shown in the form, then click *Submit*. If device login is disabled, enable it in ChatGPT security settings.

PL: Obie metody tworzą **osobną sesję** dla Home Assistant, więc Claude Code / Codex CLI na komputerze nie zostaną wylogowane.

EN: Both methods create a **separate session** for Home Assistant, so Claude Code / Codex CLI on your computer stay logged in.

## Sensory / Sensors

PL: Dla każdego okna limitu powstaje sensor z procentem **zużycia** (0–100 %). Nowe okna (np. nowy model) pojawiają się automatycznie.

EN: Each limit window becomes a sensor with the **used** percentage (0–100 %). New windows (e.g. a new model) appear automatically.

| Przykład / Example | Opis / Description |
| --- | --- |
| `sensor.claude_5h` | Claude, okno 5h / 5-hour window |
| `sensor.claude_weekly` | Claude, tydzień, wszystkie modele / weekly, all models |
| `sensor.claude_weekly_opus` | Claude, tydzień per model / weekly per model |
| `sensor.claude_extra_usage` | Claude extra usage (miesięcznie / monthly) |
| `sensor.codex_5h` | Codex, okno 5h / 5-hour window |
| `sensor.codex_weekly` | Codex, tydzień / weekly |
| `sensor.codex_code_review_weekly` | Codex code review |

PL: Atrybuty: `resets_at` (ISO, UTC), `kind` (`session` / `weekly` / `monthly` / `other`), `label`, `window_minutes`, `plan`, `provider`, `integration: dihor_ai_usage`.

EN: Attributes: `resets_at` (ISO, UTC), `kind` (`session` / `weekly` / `monthly` / `other`), `label`, `window_minutes`, `plan`, `provider`, `integration: dihor_ai_usage`.

PL: Interwał odświeżania (domyślnie 300 s, min. 60 s) zmienisz w *Konfiguruj* przy wpisie integracji. Gdy sesja wygaśnie, Home Assistant poprosi o ponowne logowanie.

EN: Change the polling interval (default 300 s, min 60 s) via *Configure* on the integration entry. If the session expires, Home Assistant asks you to re-authenticate.

## Uwagi / Notes

PL: Anthropic i OpenAI nie udostępniają oficjalnego API do limitów subskrypcji. Integracja korzysta z tych samych endpointów co Claude Code (`/api/oauth/usage`) i Codex CLI (`/backend-api/wham/usage`), więc może wymagać aktualizacji, gdy dostawcy je zmienią. Tokeny są przechowywane w konfiguracji wpisu Home Assistant.

EN: Anthropic and OpenAI do not offer an official API for subscription limits. The integration uses the same endpoints as Claude Code (`/api/oauth/usage`) and Codex CLI (`/backend-api/wham/usage`), so it may need updates when providers change them. Tokens are stored in the Home Assistant config entry.
