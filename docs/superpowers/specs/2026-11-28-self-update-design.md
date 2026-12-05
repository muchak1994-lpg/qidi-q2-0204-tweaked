# Aktualizacja Tweaked z Fluidd (02.04) - projekt

Status: zatwierdzone do zbudowania 28.11.2026 (praca tylko na komputerze, osobna gałąź).
Zbudowane i przetestowane na komputerze, a 29.11.2026 sprawdzone na drukarce autora z kluczem jednorazowym
(niżej: „Przed pierwszym prawdziwym użyciem”). Klucz wydań jeszcze nie istnieje.
Kod startowy pochodzi z innej linii tego samego autora i został tu poprawiony.

## Po co
Drukarka mówi "jest nowa wersja", jeden przycisk we Fluidd i aktualizacja robi się sama, bez komputera.

## Zasady
1. Instaluje się tylko wydanie z poprawnym podpisem Ed25519. Klucz prywatny jest trzymany poza repozytorium;
   w repozytorium jest klucz zastępczy (same zera), który odrzuca każde wydanie. Budowanie wydania sprawdza, że klucz
   publiczny w module pasuje do klucza, którym się podpisuje.
2. Tylko na wyraźne kliknięcie (`TWEAKED_UPDATE CONFIRM=YES`), nigdy sama i nigdy na starszą wersję.
3. Gdy trwa druk, pauza albo grzanie: niczego nie zapisuje i niczego nie restartuje. Gdy druk ruszy po zapisaniu
   plików, restart czeka (`TWEAKED_UPDATE CONFIRM=YES` po druku albo wyłączenie i włączenie drukarki). Do czasu
   restartu kopia starych plików zostaje.
4. (Od 1.5.0 wszystko albo nic: gdy czegoś z wydania nie da się wgrać, nie zmienia niczego; nazwy plików wydania to
   `q2-update2-*`. Wydanie możliwe tylko z komputera jest wpisane w `modules/NEEDS-PC.json` i każde następne niesie tę
   listę, więc kto je pominął, też idzie do komputera; `release.py make` sam porównuje moduły z poprzednim wydaniem i
   bez wpisu nie zbuduje paczki. Moduł, którego na drukarce nie ma (żadnego jego własnego pliku), niczego nie blokuje.
   Poniżej stan z 28.11.) Aktualizuje tylko moduły, które już są na drukarce. Moduł z plikiem w nieznanym stanie zostaje bez zmian i jest
   nazwany; tak samo każdy moduł, który dzieli z nim plik z kodem QIDI. Zmiany, które przyniosło dopiero nowe wydanie,
   są dokładane (manifest mówi, od której wersji moduł zmienia dany plik). Nowe moduły, pytania opcjonalne,
   Tailscale, powiadomienia, usunięte moduły, program ekranu, strefa czasowa, pliki generowane i odinstalowanie
   zostają po stronie instalatora na komputerze.
5. Paczka (zip) ląduje na dysku drukarki, nie w pamięci. W pamięci są tylko pliki, które faktycznie się zmieniają,
   najwyżej 64 MB; większe wydanie odsyła do instalatora na komputerze.
6. Wszystko albo nic: przy błędzie wracają pliki zapisane w TYM przebiegu (nigdy z wcześniejszego), a restartują
   się tylko usługi dotkniętych modułów. Cofanie nie nadpisuje pliku, który ktoś zmienił później (np. instalator
   z komputera). Klipper ma 240 s na gotowość po restarcie; zepsuty (error, shutdown, startup) po cofnięciu jest
   restartowany, ale gdy Moonraker milczy, obowiązuje zwykła kontrola zajętości.
7. Aktualizacja przerwana (np. zanik prądu) przy następnym przebiegu jest cofana; jeżeli wszystkie pliki zdążyły się
   zapisać, dokańczany jest tylko restart. Po starcie drukarki `q2-update-resume` zostawia prośbę, gdy czeka
   niedokończona aktualizacja: przy Klipperze w stanie error albo shutdown (nic nie może drukować, makra nie działają)
   aktualizator sam ją dokańcza albo cofa; przy gotowym Klipperze tylko pisze w konsoli, żeby uruchomić
   `TWEAKED_UPDATE CONFIRM=YES` (restart mógłby przerwać druk wznawiany po zaniku prądu). Aktualizacja, z której
   wszystkimi plikami Klipper już raz wystartował, nigdy sama się nie cofa (późniejszy błąd to nie jej wina).
   Dopisane 29.11.2026: bez tego zanik prądu w czasie czekania na zepsutego Klippera zostawiał drukarkę, której nie
   naprawiał ani aktualizator, ani instalator.
8. Po udanej aktualizacji na drukarce nie zostają kopie, ZIP-y ani pliki tymczasowe.
9. Plik VERSION zapisuje się na końcu, więc do tego czasu drukarka uznaje, że ma starą wersję.
10. Instalator z komputera i odinstalowanie działają, gdy Klipper zgłasza error (nie drukuje wtedy i nie grzeje).
    Instalacja odmawia, gdy drukarka właśnie sama kończy aktualizację, a przed pierwszym zapisem zamyka niedokończoną
    aktualizację z Fluidd (ustawia pliki sama; inaczej stara notatka kazałaby drukarce później przywrócić stare pliki).

## Części
| Część | Gdzie | Co robi |
|---|---|---|
| `tools/ed25519.py`, `tools/release.py` | komputer (i drukarka) | klucze, podpis, budowa i sprawdzenie wydania |
| `tools/local_printer.py` | drukarka | operacje `SSHPrinter` na lokalnych plikach, żeby użyć sprawdzonego kodu instalatora |
| `modules/self-update` | drukarka | makra, usługa root (path unit), `q2_update.py`; moduł opcjonalny, domyślnie wyłączony. Folder próśb należy do `qidi` (makra tylko tworzą w nim pusty plik) |
| `update-notice` | drukarka | gdy jest self-update i wydanie ma komplet plików aktualizacji, komunikat ma okienko z przyciskiem Install |
| `tools/install.py` | komputer | odinstalowanie cofa też nowsze wersje i usuwa pliki dodane z Fluidd; starsza kopia projektu odmawia pracy na drukarce zaktualizowanej do nowszej wersji |

## Wydanie
`py tools/release.py make --secret <plik klucza> --out <katalog>` (w kopii projektu z gitem i tagami wydań) buduje
trzy pliki (`q2-update-X.Y.Z.zip`, `.manifest.json`, `.manifest.json.sig`), które dołącza się do wydania na GitHubie.
Klucz: raz `py tools/release.py keygen --out <katalog poza repozytorium>`; zawartość `q2-release.public` trafia do
`modules/self-update/files/release.public`. Przed wydaniem ta sama wersja musi być w `VERSION` i w plikach `VERSION`
modułów.

## Odinstalowanie po aktualizacji
Kopie na komputerze znają tylko to, co zapisał komputer. Dlatego odinstalowanie:
- uznaje za nasz plik każdy z listy wydanych wersji albo taki, który po wyjęciu naszych zmian jest oryginałem QIDI,
- wyjmuje z plików konfiguracji zmiany w nowej lub starej wersji,
- gdy jest kopia z pierwszej instalacji: usuwa też pliki i linie dodane przez aktualizację,
- zatrzymuje usługę aktualizacji i usuwa jej foldery.
Wymaga najnowszej kopii projektu (starsza mówi o tym i niczego nie zmienia).

## Czego nie ma (świadomie)
Pobierania tylko różnic (cały zip za każdym razem), aktualizacji programu ekranu i modułów "tylko z komputera",
cofania wersji z Fluidd, sprawdzenia stanu usług innych niż Klipper po restarcie. Wydanie, które zepsułoby samego
Moonrakera, nadal wymaga ręcznej naprawy przez SSH: nikt wtedy nie odczyta, co robi drukarka.

## Przed pierwszym prawdziwym użyciem
Próba na drukarce 29.11.2026 (klucz jednorazowy, wydania próbne z plików na drukarce): instalacja, odrzucenie złego
podpisu, udana aktualizacja, cofnięcie po zepsutej i po prawdziwym zaniku prądu działały; przycisk Install nie (`;` w
komunikacie makra, Klipper QIDI ucina tam linię także w cudzysłowie; poprawione, pilnuje test
`tests/test_gcode_lines.py`). Druga próba tego samego wieczoru, tylko z przyciskiem: okienko we Fluidd, kliknięcie
Install, wydanie próbne zainstalowane (3 pliki, jeden restart Klippera, około 40 s), potem przywrócenie bez różnic.
Zostało: utworzyć klucz wydań i pierwsze wydanie; dopiero wtedy drukarka pobierze prawdziwą paczkę z GitHuba (tego
jeszcze nie sprawdzono).
