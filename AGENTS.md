# AGENTS.md

Podstawowe zasady pracy agentów w repozytorium `dihor-ha-ai-usage`.

## Kontekst projektu

- Custom integration Home Assistant instalowana przez HACS (nie add-on).
- Funkcja: sensory wykorzystania subskrypcji Claude i Codex (limity 5h, tygodniowe, per model, extra usage).
- Katalog integracji: `custom_components/dihor_ai_usage`.
- Karta do wyświetlania: `dihor-ai-usage-card` w repo `dihor-glass-cards`.

## Zasady pracy

- Komunikacja z użytkownikiem: polski.
- Małe, czytelne zmiany; nie cofaj zmian użytkownika bez zgody.
- README prowadź dwujęzycznie (PL + EN).
- Logika parsowania odpowiedzi API tylko w `parsing.py` (bez importów HA) i pokryta testami w `tests/`.
- Teksty UI: `strings.json` + `translations/en.json` + `translations/pl.json` muszą być zsynchronizowane.

## Struktura

- `api.py` – OAuth (Claude: kod PKCE, Codex: device code), odświeżanie tokenów, endpointy usage.
- `parsing.py` – normalizacja odpowiedzi do okien `{label, kind, percent, resets_at, window_minutes}` oraz danych konta (extra usage, plan/tier, status limitu, kredyty Codex).
- `coordinator.py` – odpytywanie i zapis odświeżonych tokenów do wpisu.
- `sensor.py` – dynamiczne sensory per okno limitu (z atrybutem `integration`, używanym przez kartę) i sensory konta (plan, extra usage, kredyty; bez tego atrybutu).
- `binary_sensor.py` – `Limit reached` per konto.
- `config_flow.py` – dodawanie konta, reauth, opcje.

## Weryfikacja

```bash
python -m py_compile custom_components/dihor_ai_usage/*.py
python tests/test_parsing.py
```

Wydanie: opcjonalny tag `vX.Y.Z` (zgodny z `manifest.json`) tworzy release; bez tagów HACS instaluje z gałęzi `main`.
