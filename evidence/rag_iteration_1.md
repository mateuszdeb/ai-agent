# RAG – pierwsza iteracja poprawy jakości

## Metoda

Pomiar z 4 grudnia 2026 objął [te same 10 pytań](../tests/data/rag_eval_dataset.json)
przed i po zmianach. Punkt odniesienia to kod grafu z rewizji `bc1f3ea`.
Oba przebiegi modelowe używały lokalnej Gemmy 4 12B Q4_K_M w Ollamie,
temperatury 0, trybu bez dodatkowego rozumowania, lokalnego indeksu FastEmbed
i najwyżej jednego ponowienia wyszukiwania. Każde wyszukiwanie zwracało do trzech
fragmentów. Tryb heurystyczny zmierzono na tym samym zestawie pytań.

Do obu wyników zastosowano wspólną rubrykę. Odpowiedź zalicza pytanie, gdy
zawiera wszystkie wymagane fakty i cytuje wskazany fragment. Rubryka uznaje
równoważne zapisy PLN oraz wyszczególnione parafrazy. Cytowane identyfikatory
są sprawdzane względem pobranych fragmentów. Odmowa przy dostępnym dowodzie
obniża wynik. Trafienie dokumentu i trafienie fragmentu zawierającego właściwą
procedurę liczono osobno.

Cel iteracji obejmował minimum 4/6 odpowiedzi z faktami i cytowaniem,
co najmniej 3/4 odpowiedzi prostych, przynajmniej jedno trudniejsze pytanie
rozwiązane po ponowieniu, 3/3 odmowy oraz 1/1 doprecyzowanie.

## Wyniki

| Metryka | Gemma przed | Gemma po | Heurystyka przed | Heurystyka po |
|---|---:|---:|---:|---:|
| Trafienie dokumentu źródłowego | 6/6 | 6/6 | 6/6 | 6/6 |
| Trafienie fragmentu z właściwą informacją | 5/6 | 6/6 | 5/6 | 6/6 |
| Odpowiedzi z faktami i cytowaniem | 5/6 | 6/6 | 0/6 | 0/6 |
| Pokrycie oczekiwanych faktów | 83,3% | 100% | 0% | 0% |
| Odpowiedzi na pytania proste | 4/4 | 4/4 | 0/4 | 0/4 |
| Trudniejsze pytania rozwiązane po ponowieniu | 0/2 | 1/2 | 0/2 | 0/2 |
| Prawidłowe odmowy | 3/3 | 3/3 | 3/3 | 3/3 |
| Prawidłowe doprecyzowanie | 1/1 | 1/1 | 1/1 | 1/1 |

Wynik końcowy Gemmy łączy przebieg 10 pytań z końcowym powtórzeniem obu
przypadków rozliczeniowych po korekcie ponownego wyszukiwania. W pełnym
przebiegu graf prawidłowo odmówił odpowiedzi na pytanie o wydatki na zwierzęta.
Pierwotna wersja raportu zapisała tę odmowę jako odpowiedź po ponowieniu.
W tabeli liczy się faktyczna odmowa. Kod zapisuje teraz jej status również
wtedy, gdy graf wyczerpie limit ponowień.

Cel iteracji osiągnięto w trybie lokalnego modelu. Tryb heurystyczny często
przytacza nagłówki zamiast zdań zawierających potrzebne fakty.

## Spotify i PGE

- **Podwójna opłata Spotify.** Pierwsze wyszukiwanie znalazło definicję
  duplikatu (`subscriptions_policy#002`). W bazowym przebiegu ponowienie
  zwróciło te same fragmenty i graf odmówił. Zapytanie „Spotify procedura
  postępowania z duplikatem reklamacja” dodało właściwą procedurę
  (`subscriptions_policy#003`). Gemma zacytowała ją i wskazała oznaczenie
  drugiej transakcji oraz reklamację u usługodawcy lub chargeback w banku.
- **Wysoki rachunek PGE.** Oryginalne pytanie o próg 400 zł otrzymało odpowiedź
  z pierwszego wyszukiwania, z cytowaniem `utility_contracts_faq#002`.
  Wariant „Rachunek PGE jest na 460 zł. Co sprawdzić, zanim zapłacę?” potrzebował
  ponowienia z terminami „procedura alarmowa”, „odczyt licznika” i „reklamacja”.
  Po pobraniu właściwego fragmentu Gemma podała trzy opisane w nim kroki.
- **Dodatkowe sformułowania.** W próbie przed dodaniem terminologii dokumentów
  Gemma odmówiła przy obu wariantach. Po zmianie odpowiedziała z cytowaniami
  zarówno na pytanie o rachunek PGE na 460 zł, jak i o zgłoszenie dwóch
  identycznych opłat Spotify z tego samego dnia.

## Odtworzenie pomiaru

Bieżący pomiar można odtworzyć z gotowym cache FastEmbed.

```bash
HF_HUB_OFFLINE=1 uv run --no-sync python -m agent_project.rag.evaluate --mode local --report /tmp/rag-local.md
HF_HUB_OFFLINE=1 uv run --no-sync python -m agent_project.rag.evaluate --mode heuristic --report /tmp/rag-heuristic.md
```
