# QIDI Q2 02.04 Tweaked

[English](README.md) · **Polski**

Społecznościowe poprawki i drobne ulepszenia dla drukarki 3D **QIDI Q2** z firmware **01.01.02.04** — i tylko z tą wersją.

> **Projekt nieoficjalny.** Niezwiązany z QIDI Technology, nieautoryzowany i niewspierany przez QIDI. Używasz na własne ryzyko. Miej pod ręką oficjalną paczkę firmware, żeby zawsze móc wrócić do wersji fabrycznej.

> **Stan: 1.5.12.** Wszystkie moduły budują się z oficjalnych paczek i zgadzają co do bajtu z przetestowaną drukarką; moduły były instalowane (i aktualizowane) tym instalatorem na drukarce autora (czego nie próbowano, mówi [CHANGELOG.md](CHANGELOG.md)), instalator jest testowany bez drukarki, na symulowanej drukarce, a pełna instalacja przeszła na świeżo zreflashowanej drukarce (14.11.2026). Zobacz [docs/ROADMAP.md](docs/ROADMAP.md).

## Co naprawia

102 modułów (100 instalowanych domyślnie; `phone-notifications` jest opcjonalny, przez `--with`; `kernel-v6` to tylko karta kroku jądra, który wchodzi w każdą instalację w oknie, `--kernel no` go pomija): program ekranu (kolejka druku z 03.02, bez okienka aktualizacji, światło zgaszone w druku zostaje zgaszone,
poprawki suszenia filamentu), poprawki Klippera (powtórzenia pomiaru siatki, bazowanie, fuzzy skin, wentylator
hotendu, grzałki i próg wentylatorów Boxa QIDI, błędy MCU, bezpieczny zapis ustawień i inne, kilka z oficjalnego
Klippera), makra (strażnik bazowania Z, temperatura ładowania po cieplejszym filamencie, suszenie z Fluidda),
poprawki Moonrakera i Fluidda, stały MAC Ethernetu, brakujące biblioteki AI kamery, poprawki pamięci usługi AI (w tym swap w skompresowanej pamięci RAM z kontrolą jej limitów, dla zmienionego jądra), ekran drukarki we Fluidd (podgląd i dotyk) oraz dłuższy dziennik systemowy.
**Pełna lista z problemem, który rozwiązuje każdy moduł: [docs/FIXES.pl.md](docs/FIXES.pl.md).**

Opcjonalny pomiar przepływu i pressure advance (Automm3), krok po kroku: [docs/AUTOMM3.pl.md](docs/AUTOMM3.pl.md).

## Zasady

- **Tylko 02.04.** Każda zmiana jest sprawdzana względem dokładnych plików 01.01.02.04 (SHA-256). Na innej wersji instalator odmawia działania.
- **Aktualizacje firmware zostają zablokowane.** Poprawki są robione pod 02.04; automatyczna aktualizacja po cichu by je zastąpiła. Blokada jest częścią paczki, a nie opcją.
- **W repozytorium nie ma plików QIDI** (tylko krótkie linijki, które nasze zmiany zastępują). Instalator sam pobiera oficjalną paczkę 01.01.02.04 z publicznego serwera QIDI, sprawdza jej sumę kontrolną i nanosi zmiany na Twoim komputerze.
- **Kopie na komputerze, na drukarce nic po nas nie zostaje.** Przed każdą zmianą oryginalne pliki drukarki są zapisywane na Twoim komputerze, więc każdy moduł da się cofnąć. Pliki tymczasowe na drukarce są usuwane po instalacji.
- **Dodajemy, nigdy nie podmieniamy — także na komputerze.** Profile OrcaSlicer są dodawane obok Twoich; profil, który już masz, nigdy nie zostaje nadpisany.
- **Bezpieczeństwo sieci jest po Twojej stronie.** Trzymaj drukarkę w zaufanej sieci, nie wystawiaj jej do internetu.

## Wymagania

- QIDI Q2 z firmware **01.01.02.04**, widoczna w sieci lokalnej.
- Komputer (Windows, macOS lub Linux) z **Pythonem 3.9 lub nowszym** (na Windows: z python.org lub Microsoft Store; działa polecenie `py`).
- Do profili: OrcaSlicer, w której choć raz dodano drukarkę QIDI Q2.

## Zanim zaczniesz

> **Z zainstalowanym TWEAKED nie rób żadnych aktualizacji QIDI - ani online, ani z pendrive'a.** Aktualizacja
> nadpisuje konfigurację, więc część zmian znika i drukarka zostaje w połowie przerobiona. Najpierw wróć do
> pełnego stocku: odinstaluj (niżej) i cofnij opcjonalne jądro oraz firmware głowicy, jeśli je zmieniałeś.
> Dopiero potem aktualizuj. Nie wchodź wyżej niż 01.01.02.04, jeśli chcesz wrócić do tego projektu: aktualizacja
> online z ekranu wgrywa najnowszy firmware QIDI, którego nie da się cofnąć. Ponowne wgranie paczki QIDI z
> pendrive'a, żeby naprawić zepsutą drukarkę, to co innego: [docs/RECOVERY.pl.md](docs/RECOVERY.pl.md).

- Drukarka nic nie robi: nie drukuje, nie jest w pauzie, nie suszy filamentu, nie rusza się, grzałki wyłączone.
- Znasz jej adres IP (ekran → ustawienia sieci) i hasło SSH użytkownika `mks`.
- Na komputerze otwórz terminal w tym folderze (Windows: w Eksploratorze wpisz `cmd` w pasku adresu i naciśnij Enter).

## Instalacja

**Windows, najprościej:** kliknij dwa razy `install.bat`. Zapyta o adres IP drukarki i przejdzie przez pięć
kroków poniżej, zatrzymując się przy pierwszym problemie. Hasło SSH wpiszesz kilka razy; nigdzie nie jest zapisywane.

**Ręcznie** (dowolny system):

```
py -m pip install -r requirements.txt          (raz: paramiko do SSH, capstone do budowy ekranu)
py tools/firmware.py fetch                     (pobiera i sprawdza oficjalną paczkę 02.04)
py tools/printer.py check --host IP_DRUKARKI   (tylko odczyt: czy to 02.04, co jest zmienione)
py tools/install.py plan --host IP_DRUKARKI    (tylko odczyt: co się zmieni)
py tools/install.py install --host IP_DRUKARKI (kopia na komputerze, potem instalacja; pyta o „yes”)
```

- Pierwsze budowanie pobiera też oficjalną paczkę QIDI 01.01.03.02 (ok. 245 MB; przenosimy z niej tylko kod
  kolejki druku) oraz biblioteki AI z PyPI i Debiana (ok. 100 MB). Wszystko jest sprawdzane sumami SHA-256.
- Instalator zatrzymuje się **zanim cokolwiek zmieni**, jeśli firmware to nie 01.01.02.04, drukarka jest zajęta
  albo któryś plik nie jest ani oryginałem QIDI, ani naszą wersją.
- Twoja kalibracja w `printer.cfg` zostaje: zmieniane są tylko nasze linie.
- Kopia trafia do `backups/` na komputerze. Zachowaj ten folder.
- Każdy moduł dochodzi w każdej instalacji: bierzesz projekt w całości albo wcale. Do wyboru są tylko duże, osobne
  kroki: powiadomienia na telefon, Tailscale, sprawdzenie głowicy (flash to osobne narzędzie uruchamiane samodzielnie), jądro.
- Aktualizacja zachowuje moduły opcjonalne, które już są na drukarce (nie trzeba znowu wpisywać `--with`).
- Instalator sprawdza drukarkę jeszcze raz przed zapisem i przed każdym restartem: jeśli w międzyczasie ktoś zaczął druk,
  zatrzymuje się, a Ty uruchamiasz go ponownie po druku.
- Poprawka adresu MAC działa po następnym restarcie drukarki.

### Sprawdzenie akcelerometru głowicy (tylko odczyt)

Firmware głowicy Q2 od QIDI ma znany błąd: akcelerometr daje około 390 próbek na sekundę zamiast 1600
([QIDI_Q2 #39](https://github.com/QIDITECH/QIDI_Q2/issues/39)), a większość drukarek Q2 go ma. Na końcu instalacji
instalator pyta, czy sprawdzić Twoją (`--toolhead yes|no` odpowiada z góry). Sprawdzenie tylko czyta pamięć głowicy,
mówi, czy masz ten błąd i co zalecamy, i zapisuje na PC kopię firmware głowicy. Nic nie jest flashowane: opcjonalna
ręczna poprawka jest opisana w [docs/TOOLHEAD_ACCELEROMETER.pl.md](docs/TOOLHEAD_ACCELEROMETER.pl.md) i robisz ją na
własne ryzyko.

### Dostęp zdalny (opcjonalny Tailscale)

Chmura QIDI nie obsługuje drukarek na 02.04, więc aplikacja QIDI nie połączy się z drukarką spoza domu.
Na końcu instalacji instalator proponuje **Tailscale** (darmowy, tailscale.com): Fluidd, wysyłanie z OrcaSlicera
i kamera z każdego miejsca, prywatnie - drukarkę widzą tylko urządzenia zalogowane na Twoje konto Tailscale.
Enter (tak) albo `n`. Instalator pobiera na komputer oficjalną wersję przypiętą w projekcie i sprawdza jej sumę SHA-256; zajmuje ok. 40 MB
pamięci drukarki. Moonraker dostaje adresy Tailscale jako zaufane (jak sieć domowa), inaczej Fluidd i Orca
dostałyby błąd 401. Link do logowania jest pokazywany tylko w oknie, nigdy w logu - nie udostępniaj go. Instalator może od razu pokazać link do logowania albo zalogujesz się później (uruchom
instalator jeszcze raz albo przez SSH: `sudo tailscale up --accept-dns=false --hostname=qidi-q2`).
`--tailscale yes|no` odpowiada na pytanie z góry. Odinstalowanie usuwa Tailscale, jeśli dodał go instalator.

### Powiadomienia na telefon (opcjonalne, ntfy)

Na końcu instalacji, po kolei z pozostałymi opcjonalnymi dodatkami (każdy: pytanie, tak = robione od razu, nie = następne pytanie), instalator pyta, czy ustawić wiadomości na telefon: start druku (od razu po przyjęciu pliku przez drukarkę, przed grzaniem), 25/50/75 %, koniec, **pauza z powodem**
(ze zdjęciem z kamery i przyciskami Wznów / Anuluj), błędy oraz link do filmu timelapse pod przyciskiem (otwiera się z drukarki, więc telefon musi być w sieci domowej albo w Tailscale). Używa darmowej aplikacji i serwera ntfy
(ntfy.sh) - bez konta i numeru telefonu; albo Twojego serwera ntfy. Instalator pokazuje losową nazwę kanału do zasubskrybowania w aplikacji
(w oknie, a także w pliku `backups/notify-<adres drukarki>-channel.txt` na komputerze, żeby nie przepadła po zamknięciu okna) i wysyła wiadomość próbną. `--notify yes|no` odpowiada z góry; odinstalowanie to usuwa.
Kto pozna tajny kanał komend, może wznowić albo anulować wstrzymany druk, więc trzymaj te ustawienia dla siebie.

### Aktualizacja z Fluidd (domyślnie włączona)

Dołącza do każdej instalacji żeby każdy mógł dostać nowe wersje. Gdy pojawi się nowsze wydanie, okienko we Fluidd daje
przycisk **Install** (ręcznie: `TWEAKED_UPDATE_CHECK`, potem `TWEAKED_UPDATE CONFIRM=YES`). Drukarka sama pobiera
wydanie, sprawdza podpis projektu, zanim cokolwiek zmieni, nie rusza niczego podczas druku ani grzania, a przy błędzie
przywraca stare pliki. Wydanie instaluje się w całości albo wcale: nowe moduły też są
dokładane, ale gdy któryś z nich (albo wydanie) wymaga czegoś, co umie tylko komputer, np. zmiany programu ekranu,
albo plik któregoś modułu zmieniłeś ręcznie, drukarka mówi o tym i niczego nie zmienia. Jeśli w trakcie aktualizacji zniknie prąd i Klipper nie potrafi potem wystartować, drukarka po włączeniu sama
ją dokończy albo cofnie (daj jej około dziesięciu minut); jeśli Klipper wstanie normalnie, konsola poprosi o
`TWEAKED_UPDATE CONFIRM=YES`. Aktualizację (tylko do wydania podpisanego kluczem projektu) może uruchomić każdy, kto
otworzy Twojego Fluidda.

**Z 1.4.6 i starszych: do 1.5.0 uruchom raz instalator na komputerze (`install.bat`)**; przycisk aktualizacji w tych
wersjach go nie zainstaluje.

Sprawdzone na drukarce autora 29.11.2026 z tymczasowym kluczem i wydaniami próbnymi: udana aktualizacja, odrzucenie
złego podpisu oraz cofnięcie po zepsutej aktualizacji i po zaniku prądu zadziałały. Przycisk **Install** za pierwszym
razem nie zadziałał; po poprawce, w ponownej próbie tego samego wieczoru, zadziałał. Aktualizacji do 1.5.0 z
prawdziwego wydania nie sprawdzono.

## Powrót

```
py tools/install.py uninstall --host IP_DRUKARKI
```

Wszystko wraca z kopii na komputerze (ze wszystkich uruchomień instalatora dla tej drukarki, więc zachowaj cały
folder `backups` i aktualizuj z tego samego folderu projektu); kalibracja zapisana w międzyczasie zostaje.
Zgubiłeś folder `backups` albo zmieniłeś komputer? `py tools/install.py uninstall --from-stock --host IP_DRUKARKI`
przywraca zamiast tego oryginały QIDI z oficjalnej paczki.
**Po aktualizacji z Fluidd** odinstaluj najnowszą wersją projektu: zna nowsze pliki i usuwa też te, które dodała
aktualizacja (starsza kopia powie o tym i niczego nie zmieni).

**Inne modyfikacje na drukarce?** Instalator przyjmuje tylko pliki będące oryginałami QIDI 01.01.02.04 albo
naszą wersją. Jeśli masz inne poprawki, najpierw wgraj 01.01.02.04 z pendrive'a
([docs/RECOVERY.pl.md](docs/RECOVERY.pl.md), opcja 2 - podmienia `printer.cfg` z kalibracją, więc najpierw zgraj
swoje pliki), potem uruchom instalator.

**Aktualizacja do nowszego wydania** tego projektu: pobierz je i uruchom `install` jeszcze raz – nasze
wcześniejsze wersje plików są rozpoznawane i podmieniane (z nową kopią). Zmiany: [CHANGELOG.md](CHANGELOG.md). Inne drogi powrotu (ponowne
wgranie 02.04 z pendrive'a, pełny reflash z właściwą kolejnością aktualizacji): [docs/RECOVERY.pl.md](docs/RECOVERY.pl.md).

## Profile OrcaSlicer

Co dostajesz:

| Profil | Co zmienia względem profilu QIDI dla Q2 |
|---|---|
| `Qidi Q2 0.2 / 0.4 / 0.6 / 0.8 nozzle (Tweaked)` (drukarki) | Podnoszenie Z **Normal Lift** zamiast Auto (Auto unosi w spirali nad modelem i może zostawić kolce) oraz wentylator komory ustawiany na pierwszej warstwie wg typu filamentu. Kod końca druku jest z Orki; wentylator komory gasi drukarka (moduł `end-guard`). |
| `[TL] ...` (22 profile procesu, po jednym na każdy profil QIDI Q2) | Timelapse **płynny**: głowica do każdego zdjęcia odjeżdża do tyłu, z wieżą 35 mm. OrcaSlicer wyszarza ustawienie Timelapse dla drukarek innych niż Bambu Lab („This setting requires a Bambu Lab printer”, sprawdzone w jego kodzie, v2.5.4 i main), więc te procesy niosą tę wartość same; przy cięciu jest używana. Gdy nie nagrywasz timelapse, wybierz proces **bez** `[TL]` — odjazdy wydłużają każdą warstwę. |
| `<filament> (Tweaked)` (filamenty) | Wentylator komory według materiału — niżej. Dodawane dla filamentów włączonych w twojej Orce; pozostałe możesz zaimportować. |

Instalator (`install.bat` / `tools/install.py install`) na końcu pyta, czy dodać je na komputerze, na którym działa
(`--orca yes|no`, żeby odpowiedzieć z góry). Albo ręcznie (OrcaSlicer musi być zamknięta):

```
py tools/orca_profiles.py install            # pokazuje, co doda
py tools/orca_profiles.py install --apply    # dodaje profile
py tools/orca_profiles.py status
py tools/orca_profiles.py uninstall --apply  # usuwa tylko to, co dodał, jeśli niezmienione
```

Na macOS/Linux zamiast `py` wpisz `python3`. Jeśli jesteś zalogowany do konta Orki, folder profili ma nazwę numeru konta zamiast `default`; narzędzie zapyta, którego użyć.

Profile **nie zawierają adresu drukarki ani klucza API** — połączenie ustaw sam w OrcaSlicer (ołówek przy drukarce → Połączenie).

### Profile drukarek: wentylator komory według materiału

Profile filamentów QIDI dla Q2 włączają wentylator obiegu komory (M106 P3) podczas druku dla PLA, PETG, TPU i nylonu;
ogólna biblioteka filamentów OrcaSlicer (SUNLU, eSUN, Polymaker, ... `@System`) zostawia go wyłączonego dla każdego
materiału. Profile drukarek projektu `Qidi Q2 ... (Tweaked)` ustawiają go za ciebie: raz, przed pierwszą warstwą
(`before_layer_change_gcode`, w profilu QIDI puste), według typu pierwszego filamentu. Wybierasz więc zwykłe filamenty
z biblioteki, a wentylator idzie za materiałem:

| Materiał | Podczas druku | Po druku |
|---|---|---|
| PLA (PLA+, Silk, Matte, PLA-CF, ...), TPU | 100% | 0% |
| PETG (PETG-CF, PCTG, PET-CF) | 75% | 0% |
| Nylon (PA, PA-CF, PA-GF, PPA) | 25% – trochę wymiany powietrza, komora zostaje ciepła | 0% |
| ABS, ASA, PC | 0% – jak QIDI: te trzymają ciepło w komorze | 0% |

QIDI daje 100% dla PETG i nylonu; 75% i 25% to wybór tego projektu. Inne materiały (PP, PVA, HIPS, ...) nie mają
linii z wentylatorem. Sprawdzone przez pocięcie w OrcaSlicer 2.5.2 (PLA S255, PETG S191, PA S64, ABS nic, raz przed
warstwą 1); na drukarce jeszcze nie sprawdzone. Liczy się tylko pierwszy filament: wielokolorowy druk z Boxem idzie
według pierwszego.

Wcześniejsze wersje (1.2.0 i starsze) dodawały zamiast tego kopię `(Tweaked)` każdego filamentu, a ich profile drukarek
nie mają kodu wentylatora. Przejście: zamknij OrcaSlicer i uruchom `py tools/orca_profiles.py hook --apply`. Dopisuje kod
wentylatora do profili drukarek `(Tweaked)` projektu, które go nie mają (po kopii w zip w `backups/`), i niczego więcej
nie zmienia: wpisany adres drukarki i klucz API zostają, a profil z własnym „G-code przed zmianą warstwy” jest pomijany.
(Bez `--apply` tylko wypisuje profile.) Krok OrcaSlicer w instalatorze sam o tym przypomina, gdy znajdzie taki profil, i
mówi też, gdy twoja Orca jest starsza niż 2.5.2 (wersja, z którą kod sprawdzono) - warto ją zaktualizować. Stare kopie
filamentów usuniesz przez `py tools/orca_profiles.py uninstall --apply` (tylko niezmienione pliki dodane przez projekt,
po kopii w zip); zostawione nie szkodzą.

## Licencja i źródła

Kod w tym repozytorium jest na licencji [GNU GPL v3.0](LICENSE). Źródło każdej poprawki jest wskazane w
[docs/FIXES.pl.md](docs/FIXES.pl.md). Podziękowania dla:

- [Klipper](https://github.com/Klipper3d/klipper) - Kevin O'Connor i współautorzy (GPL-3.0): kilka przeniesionych poprawek.
- [Valve-Oil](https://github.com/thelegendtubaguy/Valve-Oil) - thelegendtubaguy (GPL-3.0): poprawka powtórzeń pomiaru, taka sama jak u nich dla Max 4 / Plus 5, optymalizacje timerów i wysyłania statusu w Klipperze (dostosowane do 02.04) oraz silnik flashowania głowicy używany przez `tools/thr_flash.py` (`tools/vendor/valveoil-thr`, bez zmian).
- [n3oney](https://github.com/qidi-community/q2-wiki/tree/main/content/randomize-probing) (wiki Q2 qidi-community): pomysł losowego punktu bazowania Z, żeby rozłożyć zużycie płyty.
- AFSFigueiredo ([QIDI #34](https://github.com/QIDITECH/QIDI_Q2/issues/34)): poprawka podtrzymania grzałek Boxa, przetestowana na ponad 8000 zmian filamentu.
- ValitovTimur ([QIDI #23](https://github.com/QIDITECH/QIDI_Q2/issues/23)): analiza błędu „Min or 0” grzałki Boxa i poprawka, którą wdraża `box-fixes`.
- ololonly ([QIDI #25](https://github.com/QIDITECH/QIDI_Q2/issues/25)): zgłoszenie i analiza, z których powstał `box-fan-threshold`.
- QIDI: kolejka druku, zapasowe DNS i scalanie statusu w Moonrakerze pochodzą z własnego firmware QIDI 01.01.03.02.
- Wcześniejsza praca: **Codex** (asystent AI firmy OpenAI, u nas pieszczotliwie „Stefan”, a.k.a. „wujek Codex”), który zbudował z autorem pierwsze moduły i poprawki.
- Zbudowane razem z **Claude** (asystent AI firmy Anthropic), który analizował kod QIDI, napisał i przetestował większość zmian razem z autorem na jego drukarce. Pliki w `orca-profiles/` pochodzą od profili QIDI dołączonych do OrcaSlicer — zobacz [orca-profiles/NOTICE.md](orca-profiles/NOTICE.md).

QIDI, QIDI Q2 i powiązane nazwy są znakami towarowymi ich właścicieli i służą tu tylko do wskazania, dla jakiej drukarki jest ten projekt.
