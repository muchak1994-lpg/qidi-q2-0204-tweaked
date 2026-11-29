# Co naprawiają moduły

[English](FIXES.md) · **Polski**

Każdy moduł to mała, osobna zmiana względem oryginalnych plików QIDI 01.01.02.04. Wszystkie działają na
drukarce autora; „przetestowane” poniżej oznacza konkretny test fizyczny ponad zwykłe używanie.
Lista: `py tools/build.py --list`; pominięcie modułu: `--skip MODUŁ`.

Źródła w nawiasach: **QIDI #nn** = zgłoszenie w [QIDITECH/QIDI_Q2](https://github.com/QIDITECH/QIDI_Q2/issues),
**Klipper** = przeniesiona poprawka z oficjalnego Klippera, **Valve-Oil** = ta sama poprawka co w
[Valve-Oil](https://github.com/thelegendtubaguy/Valve-Oil) (thelegendtubaguy, GPL-3.0) dla QIDI Max 4 / Plus 5.

## Program ekranu

| Moduł | Problem w fabrycznym 02.04 | Co robi moduł |
|---|---|---|
| `screen-program` | Program ekranu potrafi się wysypać przy rzadkich zdarzeniach z MCU/głowicy, a jego historia druków potrafi się rozjechać. | Przebudowuje program ekranu na Twoim komputerze z programu QIDI 02.04 i kodu kolejki z oficjalnego programu QIDI 03.02, dodaje synchronizację historii i wpis wersji. Każdy etap sprawdzany sumą SHA-256. |
| `update-check-off` | Okienko „nowy firmware” namawia do aktualizacji online, która na zawsze zastąpiłaby 02.04. | Wyłącza sprawdzanie aktualizacji (jeden bajt w programie ekranu). |
| `firmware-download-guard` | Drukarka może w tle pobrać paczkę aktualizacji. | Folder pobierania tylko do odczytu (flaga immutable). Cofnięcie: `uninstall`. |
| `printer-timezone` | Po reflashu drukarka chodzi na UTC: czas we Fluiddzie, w historii i w logach jest przesunięty o godzinę lub dwie. | Ustawia strefę czasową drukarki taką jak na komputerze, z którego leci instalator (nazwy stref Windows tłumaczone tabelą Unicode CLDR). Strefa, której komputer albo drukarka nie zna, zostaje bez zmian; nigdy nie zatrzymuje instalacji. W pełni działa po następnym restarcie. Cofnięcie: `uninstall` (poprzednia strefa wraca). |
| `dark-mode-light` | Wyłączenie światła w trakcie druku jest cofane przez ekran i wykrywanie spaghetti. | **Dark mode:** wyłączenie światła w trakcie druku = światło i wykrywanie spaghetti wyłączone do końca druku. Dotknięcie ekranu daje chwilowe światło; włączenie światła kończy tryb (wykrywanie wraca po 60 s). Przetestowane. |
| `screen-drying-layout` | Na stronie suszenia czas oraz temperatury stołu i komory nachodzą na listę kroków (angielskie napisy łamią się na dwie linie). | Układa te trzy wartości w jednej linii pod krokami (jedenaście wartości położenia w programie ekranu). Sprawdzone na ekranie. |
| `screen-drying-start-button` | Po restarcie programu ekranu w trakcie suszenia przycisk Start na stronie suszenia zostaje szary (wyłączony) po końcu suszenia. Stop na ekranie wychodzi ze strony suszenia na listę Funkcje, a suszenie zakończone z upływem czasu kończy się na ustawieniach suszenia. | Po końcu suszenia przycisk Start jest sprawdzany ponownie regułą QIDI (wyłączony tylko wtedy, gdy drukarka jest zajęta). Każdy koniec suszenia - upływ czasu, Stop na ekranie, stop z Fluidda albo z konsoli - kończy się na stronie ustawień suszenia. Stop zwykle oznacza „coś jest nie tak, jak chciałem”: chcesz zmienić filament, temperaturę albo czas i zacząć od nowa, a nie wylądować na liście Funkcje; z ustawień „wstecz” dalej prowadzi do listy Funkcje i strony głównej. Sprawdzone: restart w trakcie suszenia, koniec czasu, Stop na ekranie po starcie krokami z ekranu i po starcie z Fluidda (ekran przychodzący ze strony głównej), stop z konsoli, „wstecz” potem. |
| `screen-drying-countdown-roundup` | Pozostały czas suszenia jest zaokrąglany w dół: 5-minutowe suszenie zaczyna od 04min, a przez całą ostatnią minutę pokazuje 00min. | Zaokrąglanie w górę: 05min ... 01min; powyżej godziny pełne godziny w górę. Sprawdzone na ekranie (07min na starcie 7-minutowego suszenia, 05min, 01min). Po upływie czasu moduł suszenia QIDI potrafi wyłączyć się dopiero po kilku minutach; ekran pokazuje wtedy 00min. |
| `screen-gradient-cache-off` | Po końcu suszenia przycisk Start na stronie suszenia potrafi zostać narysowany na szaro, choć działa (dotknięcie uruchamia kroki suszenia). Przyczyna: biblioteka grafiki ekranu (LVGL 8.3) zapamiętuje ostatni gradient kolorów według adresu w pamięci i rozmiaru, a nie według koloru, więc szary wygląd (wyłączony) jest użyty ponownie dla włączonego przycisku. | Pamięć gradientów jest wyłączona (jedna instrukcja: rozmiar 0, obejście podane przez LVGL): każdy gradient jest liczony przy rysowaniu. Przetestowane: stary szary gradient zostawiony w pamięci dał szary przycisk przy włączonej pamięci i niebieski przy wyłączonej, przy tym samym przerysowaniu po wybudzeniu. |
| `screen-drying-autoshow` | Po starcie suszenia z Fluidda ekran zostaje na bieżącej stronie (i ciemny, jeśli spał). | Ekran budzi się jak po jednym dotknięciu (podświetlenie, światło w komorze, potem sam zasypia) i otwiera stronę suszenia tak, jak dochodzi do niej użytkownik (przez listę Funkcje, bez jej pokazywania), więc „wstecz” ze strony suszenia prowadzi na listę Funkcje jak po starcie z ekranu. Budzi się też po końcu suszenia oraz na linijkę konsoli `q2_wake_screen` (wysyłaną przez „Opuść stół” w oknie suszenia Fluidda). Sprawdzone: start poleceniami Fluidda przy uśpionym ekranie, koniec suszenia przy uśpionym ekranie. |

## Klipper (ruch, grzałki, czujniki)

| Moduł | Problem | Poprawka |
|---|---|---|
| `fuzzy-skin-extrusion` | „Akumulator” ekstrudera QIDI pomija drobne ruchy E i liczy E podwójnie w fuzzy skin w trybie **wytłaczania**: dziury i kropki. | Zostawia wartości E ze slicera bez zmian. Przetestowane wydrukiem fuzzy. |
| `hotend-fan-hysteresis` | Wentylator hotendu przełącza się przy 50 °C bez histerezy, a ponowne grzanie przy pracującym wentylatorze może dać fałszywy alarm. | Dodaje histerezę i zamyka lukę w nadzorze. Przetestowane. |
| `box-heater-keepalive` | Grzałki Boxa QIDI suszące w trakcie druku potrafią zatrzymać Klippera błędem „max_duration” (QIDI #34). | Sygnał podtrzymania wysyłany wcześniej, tylko dla grzałek Boxa; limit bezpieczeństwa bez zmian. Zgłoszona poprawka: 8000+ zmian filamentu bez wyłączenia. |
| `box-fixes` | Ustawienia grzałek Boxa są niewidoczne dla sprawdzania konfiguracji Klippera, więc Fluidd odrzuca każdą temperaturę grzałki Boxa komunikatem "Min or 0" (QIDI #23, #18). | Rejestruje je jak pozostałe ustawienia grzałek; Fluidd dostaje wtedy limity grzałki Boxa. |
| `box-fan-threshold` | Progu wentylatorów grzałki Boxa QIDI (powyżej 35 °C w Boxie wentylatory pracują, nawet gdy Box nie grzeje) nie da się zmienić na stałe: zmiana w box.cfg, opisana w wiki QIDI, znika przy następnym uruchomieniu - program ekranu przy każdym starcie zapisuje na plik własny wzór box.cfg (QIDI #25; tak samo w 03.02). | `SET_BOX_FAN_TEMP TEMP=40` ustawia próg dla obu wentylatorów każdego Boxa; wartość trzymana w saved_variables.cfg i nakładana przy każdym starcie Klippera. `SET_BOX_FAN_TEMP` pokazuje próg, `TEMP=0` wraca do box.cfg. Zakres 25-60 °C. Pliki QIDI bez zmian. Sprawdzone na drukarce bez Boxa; część z wentylatorami tylko na atrapach (brak Boxa do testu). |
| `mcu-ack-timeout` | Po utracie połączenia z MCU Klipper może się zawiesić zamiast zgłosić błąd. | Czytelny błąd „No communication with MCU” (Klipper). |
| `serialqueue-fixes` | Przy błędzie startu kolejki portu szeregowego nie są zamykane potoki ani zwalniana pamięć. | Poprawne sprzątanie (Klipper). |
| `pressure-advance-history` | Wyciek pamięci przy resecie ekstrudera. | Zwalnia starą historię pressure advance (Klipper). |
| `stepcompress-far` | Krok daleko w przyszłości może zostać zapisany za końcem kolejki kroków. | Klipper PR #7421 (Kevin O'Connor). |
| `tmc-direction-event` | Literówka w nazwie zdarzenia: sterowniki TMC nie dowiadują się o zmianie kierunku silnika. | Poprawna nazwa zdarzenia. |
| `z-offset-persistence` | Tymczasowe offsety Z ustawiane przez makra QIDI mogą zapisać się jak Twój offset Z. | Tymczasowe offsety są oznaczane i nie zapisują się. |
| `save-variables-atomic` | Zanik prądu w trakcie zapisu ustawień może zostawić pusty plik ustawień; Klipper może potem nie wstać. | Zapis do pliku tymczasowego i podmiana (atomowo); identyczna treść nie jest przepisywana. |
| `external-slot16-literal` | Po ładowaniu z zewnętrznej szpuli QIDI zapisuje `slot16`, czego zapis ustawień nie przyjmuje. | Przyjmuje dokładnie tę wartość. |
| `ai-fixes` | Pauza, wznowienie lub anulowanie w trakcie czekania na kontrolę obcych obiektów AI psuje stan druku; komunikaty AI mają popsute znaki. | Komendy działają poprawnie w trakcie kontroli; kodowanie tekstu naprawione. Kontrola płyty przed drukiem, wyłączona przez QIDI w 02.04, znów działa (można ją wyłączyć na ekranie): zanim popatrzy, w razie potrzeby bazowane są X i Y, a głowica odjeżdża do tylnego prawego rogu (stół jedzie tylko w dół, Z nie jest bazowane), a AI rusza 5 s po włączeniu światła; patrz *AI kamery* niżej. Ruch sprawdzono na jednej drukarce bez grzania i druku (26.11.2026); w prawdziwym druku jeszcze nie widziany i nie wiadomo, czy AI widzi stamtąd prawdziwy przedmiot. |
| `console-english` | Część komunikatów w konsoli jest po chińsku (synchronizacja światła, przełączniki i czułość AI, sprawdzanie płyty PEI, wznawianie po zaniku prądu). | Komunikaty po angielsku. |
| `mcu-restart-shutdown` | Gdy płytka sama się zrestartuje (np. Box QIDI straci zasilanie), kod zatrzymania Klippera wywraca się błędem zamiast bezpiecznie zatrzymać drukarkę. | Brakujący domyślny parametr (Klipper 9ce631e8). |
| `homing-trsync` | Bazowanie z dwiema płytkami (Q2 bazuje Z czujnikiem w dyszy na płytce głowicy): komunikaty konfiguracji mogły iść za późno, a do płytki mógł trafić krótszy limit czasu. | Dwie poprawki z Klippera (8e6e467e, 29d4ec2d). |
| `heater-comm-loss-message` | Przy utracie połączenia z płytką najpierw może pojawić się błąd grzałki zamiast prawdziwej przyczyny. | 7 s zamiast 5 s, zanim odczyt temperatury uznawany jest za nieaktualny (Klipper 46912431). |
| `serialqueue-clock-margin` | Komunikaty planowane daleko naprzód nie mają zapasu na przepełnienie 31-bitowego licznika zegara płytek. | Większy zapas (Klipper 867d73f0). |
| `probe-retry-fix` | Gdy dwa pomiary punktu (siatka, Z tilt) się nie zgadzają, czujnik w dyszy jest zerowany, gdy dysza jeszcze naciska na stół - kolejne pomiary wyzwalają się w powietrzu - a licznik prób zaczyna od nowa, więc punkt, który się nigdy nie zgodzi, jest mierzony w nieskończoność i start druku wisi. | Zerowanie po uniesieniu dyszy, jak przed każdym punktem; najwyżej `samples_tolerance_retries` prób, potem błąd. Ta sama poprawka co w Valve-Oil (Max 4, Plus 5). |
| `power-loss-resume-homing` | Wznowienie druku po prawdziwym zaniku prądu kończy się wyłączeniem Klippera w trakcie bazowania X/Y („Homing failed due to printer shutdown”): sterowniki X/Y wracają zresetowane i włącza je dopiero sam ruch bazowania, a kod TMC Klippera zatrzymuje głowicę w środku tego ruchu ([QIDITECH/klipper#18](https://github.com/QIDITECH/klipper/issues/18), z logami). | Sekwencja wznowienia najpierw włącza silniki X i Y, czeka, a dopiero potem bazuje - poprawka sprawdzona w tym zgłoszeniu wielokrotnym odcinaniem prądu. Zwykłe bazowanie bez zmian. 02.04: sprawdzone budowaniem, jeszcze nie zanikiem prądu na naszej drukarce. |
| `reactor-timer-scan` | Pętla timerów Klippera mogła ponownie uzbroić timer, gdy jego funkcja jeszcze działała, i liczyła następne wybudzenie okrężną drogą. | Timer nie jest uzbrajany ponownie, dopóki jego funkcja działa albo czeka (brak zagnieżdżonego uruchomienia; bezpiecznie, try/finally); następne wybudzenie liczone lokalnie. Jedna świadoma zmiana: prośba o ponowne uruchomienie czekającego timera „teraz” jest pomijana - własny kod Klippera na tym nie polega. Z Valve-Oil (thelegendtubaguy), dostosowane do 02.04. |
| `webhooks-status-diff` | Klipper przy każdej aktualizacji porównuje każdy obiekt statusu dla każdego klienta (Fluidd, Moonraker, ekran), także gdy nic się nie zmieniło, i uruchamia głębokie porównanie QIDI nawet dla równych wartości. | Niezmienione obiekty są pomijane, a głębokie porównanie działa tylko, gdy wartość się różni. Wysyłane są te same wiadomości, przy mniejszej pracy. Z Valve-Oil (thelegendtubaguy), dostosowane do 02.04. |
| `box-homing-timeout` | Domyślnie włączony (bez Boxa nic nie zmienia). Przy 3 i więcej QIDI Boxach zmiana filamentu potrafi zatrzymać druk błędem "Communication timeout during homing" (QIDI_Q2 #33): bazowanie z udziałem płytki Boxa ma tylko 50 ms na odpowiedź między płytkami. | Bazowanie z udziałem płytki Boxa dostaje 250 ms (wartość samego Klippera dla jednej płytki); bazowanie Z i cała reszta zostają przy 50 ms. Na podstawie zgłoszenia - sam timeout nietestowany tutaj (brak Boxa); bazowanie G28 sprawdzone na drukarce bez Boxa. |

## Makra i konfiguracja

Twoja kalibracja (blok `#*# SAVE_CONFIG`) zostaje: w Twoich plikach zmieniane są tylko te linie.

| Moduł | Co się zmienia |
|---|---|
| `idle-timeout-drying` | Czas bezczynności 12 h → 5 min (grzałki off), osobne komunikaty „pauza” / „bezczynność”, silniki off; suszenie w komorze dalej działa. Start suszenia odrzucany, jeśli stół nie jest opuszczony (Z ≥ 190) i gdy drukarka jest zajęta (druk, pauza, ruch, trwające zadanie); stop trafia do QIDI tylko w trakcie suszenia, więc nie wyłączy grzałek w trakcie druku; drugi start i `prepare_filament_dry` odrzucane, gdy suszenie już trwa (najpierw stop); `prepare_filament_dry` odrzucane, gdy drukarka jest zajęta; sygnał dźwiękowy (jak po końcu druku), gdy suszenie skończy się samo. |
| `resume-after-heating` | Po pauzie przepłukanie czeka, aż dysza znów będzie gorąca. |
| `park-rear-right` | Po druku lub zatrzymaniu głowica staje z tyłu po prawej, żeby kamera widziała stół. |
| `z-home-guard` | Samo „bazuj Z” (przycisk Home Z we Fluiddzie, strona urządzenia w QIDI Studio, konsola: `G28 Z`) bazuje Z dyszą jako czujnikiem tam, gdzie akurat stoi głowica - także nad koszem albo krawędzią płyty. Pełne bazowanie najpierw stawia głowicę na środku, samo Z - nie. Samo „bazuj Z” jest odrzucane, chyba że X i Y są zbazowane, a dysza jest nad płytą (X od 0 do poniżej 271, Y od 5 do poniżej 271 - co najmniej 5 mm od zmierzonych krawędzi PEI); głowica nigdy sama się nie rusza, komunikat mówi, żeby przesunąć ją nad płytę albo użyć pełnego bazowania. Pełne bazowanie, druk i wszystkie makra QIDI bez zmian (kalibracja płyty z ekranu bazuje Z w punkcie X240 Y32, w dozwolonym obszarze). Ta sama zasada co „Z safe homing” w Marlinie 1.0. |
| `z-home-random-point` | Q2 bazuje Z, dociskając dyszę do płyty, a pełne bazowanie robi to zawsze na środku płyty - kilka razy na każdy druk - co zużywa PEI w miejscu, gdzie stoi najwięcej wydruków. Pełne bazowanie bazuje Z w losowym punkcie do 10 mm od środka (pomysł: n3oney, wiki Q2 qidi-community), tylko przy świeżej siatce stołu przed każdym drukiem (G29 k=1, domyślnie); przy zapisanej siatce (k=0) środek zostaje stały, żeby siatka pasowała. |
| `start-keep-xy` | Opcjonalny (`--with start-keep-xy`). Start druku QIDI bazuje wszystkie osie trzy razy, także gdy X i Y były zbazowane chwilę wcześniej. Dwa z tych bazowań zachowują X i Y i bazują tylko Z: pierwsze, tylko zaraz po kontroli obcych przedmiotów, która sama je zbazowała i przeszła, oraz to w `G29` przed siatką stołu, gdy start druku sam zbazował wszystko. Pełne bazowanie, bazowanie po obcinaku filamentu i `G29` wywołane osobno zawsze bazują wszystko. Jeszcze nie próbowane przy starcie druku. |
| `thr-accel-check` | Firmware głowicy Q2 od QIDI ma błąd akcelerometru: około 390 próbek na sekundę zamiast 1600 (QIDI_Q2 #39), więc kalibracja Input Shapera widzi tylko część drgań. | Tylko sprawdzenie, bez zapisu: `TWEAKED_THR_CHECK` mierzy częstotliwość i rozpoznaje bootloader i firmware głowicy (odczyt pamięci, nic nie jest zapisywane), a na życzenie robi ich kopię. Instalator na końcu pyta, czy to uruchomić, i mówi, czy masz ten błąd. Flashowanie zostaje ręczne, na własne ryzyko: [TOOLHEAD_ACCELEROMETER.pl.md](TOOLHEAD_ACCELEROMETER.pl.md). |
| `external-filament-load-finish` | Po ładowaniu zewnętrznego filamentu: wentylator i grzałka off. |
| `load-temp-memory` | Ładowanie nowego filamentu po cieplejszym (PLA po PETG, ABS czy PA) grzeje tylko do temperatury nowego, więc resztka starego materiału w dyszy jest za gęsta: trzeszczenie, zmielony albo pęknięty filament (QIDI #26). Drukarka pamięta temperaturę materiału w dyszy (ładowanie, wyładowanie, start i koniec druku). Pierwsze wepchnięcie (80 mm) idzie w wyższej z dwóch temperatur, przepłukanie po nim w temperaturze nowego filamentu; wyładowanie też w wyższej. Gdy nic cieplejszego nie zapamiętano: jak u QIDI. Dotyczy ładowania i wyładowania z ekranu i Fluidda (M604 / M603); zmiany filamentu z Boxa w trakcie druku bez zmian. |
| `end-guard` | Grzałka komory i wentylatory off na koniec druku i po suszeniu. Przetestowane. |
| `filament-wipe` | Dodatkowe makro przepłukania i wytarcia (`FILAMENT_WIPE`); nie zastępuje makra QIDI. |
| `screws-tilt` | Pomoc przy regulacji śrub stołu. |
| `mcu-temperatures` | Przybliżone temperatury płyty głównej / elektroniki widoczne we Fluiddzie. |

## Moonraker i Fluidd

| Moduł | Co się zmienia |
|---|---|
| `print-cache-protection` | Dwa starty druku w tej samej chwili nie psują już pamięci podręcznej druku; ekran pokazuje informacje o pliku (miniatura, czas). |
| `3mf-cache` | Metadane i miniatury 3MF wyciągane raz na plik, a nie przy każdym zapytaniu. |
| `orca-object-height` | Wysokość obiektu i liczba warstw z metadanych slicera, a nie z ruchów parkowania w G-code. |
| `emmc-info` | Fluidd pokazuje prawdziwe dane eMMC. |
| `gcode-history` | Wielolinijkowa komenda w konsoli zostaje jednym wpisem historii. |
| `timelapse-capture-recovery` | Jedna nieudana klatka timelapse nie zatrzymuje całego timelapse. |
| `timelapse-progress-note` | Jedna krótka notatka w konsoli "Timelapse is on: layer N/total" na warstwie 1 i potem co 50 warstw. Sprawdzone w prawdziwym druku 23.11.2026. |
| `fluidd-console-filters` | Ukrywa w konsoli Fluidd wewnętrzne linie: echo komendy timelapse po każdej klatce, kod statusu usługi AI (`noodle=0 status=0`, przy każdym restarcie usługi), echo komendy wiadomości na telefon i komendy powiadomienia o wersji (czerwona linia z komunikatem zostaje). Sześć filtrów konsoli w zapisanych ustawieniach Fluidd (każda przeglądarka); linie są tylko ukryte na ekranie, twoje filtry zostają, odinstalowanie przywraca zapisaną listę. |
| `phone-notifications` | OPCJONALNE (pytanie instalatora lub `--notify yes`). Wiadomości na telefon przez darmową aplikację ntfy: start druku (po pierwszej warstwie), 25/50/75 % z czasem, godziną końca i czasem do końca, koniec, anulowanie, **pauza z powodem** (AI makaron, AI obcy przedmiot, brak filamentu, M0/M25 w G-code, ręczna) ze zdjęciem z kamery i przyciskami Wznów / Anuluj, błędy drukarki oraz druk przerwany restartem lub zanikiem prądu. Po wydruku z timelapse przycisk wysyła film. Nie potrzeba konta ani numeru telefonu; nazwy kanałów są losowe i tajne. Sama pauza bez zmian (stock QIDI zostawia stół i komorę grzane). Jeszcze nie testowane na prawdziwym druku. |
| `fluidd-fixes` | Fluidd: nazwy plików i folderów ze spacjami / znakami specjalnymi, postęp wysyłania/pobierania osobno dla każdego pliku, przyciski działające w pauzie, temperatura SoC, zajętość dysku, rozsądny czas do końca na starcie druku, informacje o serwerze zachowane przy resecie Klippera, ukryte okna przy rozłączeniu. |
| `send-and-print-guard` | Pilnuje, żeby „Upload & Print” we Fluiddzie działał (sprawdza przy starcie i co noc). |
| `fluidd-drying-button` | Pozycja „Suszenie filamentu” na końcu lewego panelu nawigacji Fluidda (telefon i komputer). Otwiera okno z nastawami z ekranu drukarki (15 rodzajów filamentu, temperatura stołu do 100 °C, czas 1-24 h) i wysyła te same polecenia co ekran (`prepare_filament_dry`, `SET_FILAMENT_DRY`). Plik programu Fluidda nie jest zmieniany. Gdy drukarka jest zajęta, pozycja suszenia pokazuje komunikat „drukarka jest zajęta” zamiast okna (jak ekran). Start (zielony) jest szary, dopóki stół nie jest opuszczony, „Opuść stół” budzi też ekran, Stop jest szary, gdy nic się nie suszy. Przetestowane: opuszczenie stołu, start, pozostały czas, stop. |
| `fluidd-z-like-screen` | We Fluiddzie (także w QIDI Studio) strzałka w dół dla Z podnosiła stół **do góry**, w stronę dyszy (fabryczne ustawienie Fluidda od QIDI), a na ekranie drukarki „dół” opuszcza stół - łatwo zgnieść dyszę. Ustawienie kierunku Z we Fluiddzie jest ustawione tak, żeby odwzorowywało ekran drukarki: dół = stół w dół, góra = stół w górę. X i Y już zgadzały się z ekranem. Po instalacji raz odśwież otwartą stronę Fluidda. Odinstalowanie przywraca wcześniejsze ustawienie. |
| `fluidd-full-display` | Ustawienie Fluidd "Enable Full Display" włączone (ustawienie Fluidd w bazie drukarki, działa w każdej przeglądarce). |
| `fluidd-bed-mesh-card` | Fluidd od QIDI ma kartę siatki stołu wyłączoną na pulpicie (jest tylko na stronie Tune). Karta jest włączana w zapisanym układzie Fluidda na drukarce, więc po bazowaniu można wczytać albo zmierzyć siatkę i zobaczyć odchyły w 3D na pulpicie, w każdej przeglądarce. Twój własny układ kart zostaje. Odinstalowanie przywraca zapisany układ. Po instalacji raz odśwież otwartą stronę Fluidda. |
| `moonraker-box-status-merge` | Klipper od QIDI wysyła tylko zmienione zagnieżdżone części stanu Boxa i suszenia, a Moonraker 02.04 łączył je tylko o jeden poziom, więc w swojej podręcznej kopii gubił pozostałe pola (np. czas końca suszenia, dane slotów Boxa). Aplikacja QIDI dostaje z tej kopii pełne odświeżenie co 30 s. Zagnieżdżone aktualizacje są łączone w głąb - poprawka samego QIDI z 03.02. Fluidd i okno suszenia czytają Klippera bezpośrednio i nie były dotknięte. |
| `printer-screen-view` | Domyślnie włączony (`--skip printer-screen-view`). Pozycja „Ekran drukarki” w lewym panelu Fluidd otwiera okno z żywym obrazem ekranu dotykowego drukarki (ok. dwa razy na sekundę, gdy okno jest otwarte). Tylko podgląd: nic nie jest wysyłane na ekran ani do drukarki. Mała usługa czyta ekran tylko wtedy, gdy ktoś prosi o obraz. |
| `printer-screen-touch` | Domyślnie włączony (`--skip printer-screen-touch`), wymaga `printer-screen-view`. Przycisk „Dotyk wł./wył.” w tym oknie. Dotyk jest wyłączony przy każdym otwarciu okna; po włączeniu kliknięcie w obraz naciska to samo miejsce na prawdziwym ekranie (może obudzić ekran, nacisnąć Home, Stop, Pauzę, ruszyć osiami). Najwyżej 4 kliknięcia na sekundę. |

## System

| Moduł | Co się zmienia |
|---|---|
| `ethernet-mac` | Własny, stały adres MAC Ethernetu od pierwszej chwili startu (QIDI #28). Generowany dla każdej drukarki; działa po restarcie. |
| `klipper-priority` | Klipper dostaje procesor pierwszy (Nice -10). |
| `restart-on-exit` | Klipper i Moonraker wstają same także po zwykłym wyjściu. |
| `legacy-qidilink-cleanup` | Wyłączone stare usługi zdalne QIDILink / FRP. |
| `adb-root-shell-off` | System QIDI uruchamia Android Debug Bridge (`usbdevice.service`); daje każdemu w sieci powłokę roota bez hasła (port 5555, sprawdzone na Q2 02.04). Wyłączone; pomijane, jeśli drukarka nie ma takiej usługi. Aktualizacje, recovery i reflash z niego nie korzystają. |
| `qidi-tuning-calm` | Skrypt strojenia CPU od QIDI ustawia priorytety i kończy pracę, a systemd uruchamiał go ponownie mniej więcej co 35 s (30 s czekania w skrypcie + 3 s), bez końca. Teraz mniej więcej co 1,5 min (te same ustawienia, plik drop-in; pliki QIDI bez zmian). |
| `journal-retention` | Domyślnie włączony (`--skip journal-retention`): logi systemowe 7 dni, do 2 GB, do diagnostyki. |
| `dns-fallback-global` | Skrypt sieci w 02.04 dopisuje po DNS z routera chińskie publiczne DNS 114.114.114.114 i 223.5.5.5 jako zapasowe; przy typowym routerze domowym jeden z nich trafia na listę DNS drukarki. Międzynarodowa paczka QIDI 03.02 używa 1.1.1.1 i 8.8.8.8. Ta jedna linijka skryptu jest zmieniona na 1.1.1.1 i 8.8.8.8, jak w 03.02; reszta skryptu QIDI zostaje. Działa od następnego połączenia z siecią albo restartu; deinstalacja przywraca linijkę QIDI. |
| `update-notice` | Domyślnie włączony (`--skip update-notice` go pomija). Co 12 godzin drukarka pyta GitHuba o najnowsze opublikowane wydanie tego projektu (jedno małe zapytanie, nazwa ogólna, nic o Tobie) i gdy jest nowsze od zainstalowanego, pokazuje JEDEN komunikat na wydanie: czerwoną linię w konsoli Fluidd, okienko na ekranie drukarki, a z phone-notifications także wiadomość na telefon. Sam niczego nie pobiera ani nie instaluje i nigdy nie odzywa się w trakcie druku. Gdy zainstalowany jest `self-update` i wydanie ma paczkę aktualizacji, otwiera też we Fluidd okienko z przyciskiem Install (bez kliknięcia nic się nie dzieje). |
| `self-update` | OPCJONALNE (pytanie instalatora lub `--with self-update`). Aktualizacja Tweaked z Fluidd: `TWEAKED_UPDATE_CHECK` (albo powiadomienie o wersji) otwiera okienko z Install. Drukarka pobiera najnowsze wydanie, sprawdza podpis Ed25519 kluczem zainstalowanym z modułem, potem rozmiar i sumę SHA-256 paczki i każdego zapisywanego pliku, i aktualizuje moduły, które już ma, tym samym kodem co instalator. Nigdy w trakcie druku ani grzania, nigdy na innym firmware, nigdy na starszą wersję, nigdy bez kliknięcia. Przy błędzie albo gdy Klipper nie jest gotowy cztery minuty po restarcie, wracają stare pliki; aktualizacja przerwana zanikiem prądu jest cofana przy następnym przebiegu. Nowe moduły, program ekranu, strefa czasowa, pliki generowane i pliki zmienione ręcznie zostają dla instalatora na komputerze. Jeszcze niesprawdzone na drukarce; klucz wydań jeszcze nie istnieje, więc do tego czasu drukarka odrzuca każde wydanie. |
| `maintenance-reminders` | Liczy godziny druku i po wydruku, który przekracza wielokrotność 100 h (prowadnice X/Y) lub 300 h (śruby Z, wentylatory), pokazuje jedno okienko z przypomnieniem na ekranie drukarki (i wiadomość na telefon, gdy jest phone-notifications). Tylko przypomnienie, raz na interwał; `TWEAKED_MAINT_STATUS` we Fluidd pokazuje godziny. Liczenie zaczyna się od instalacji. |

## AI kamery

> **Co tu znaczy „naprawione”:** w fabrycznym 02.04 AI kamery w ogóle nie działa (programowi brakuje bibliotek,
> a przebieg druku sypie się wokół kontroli). Te moduły sprawiają, że AI **działa jako funkcja**, dokładnie tak,
> jak zaprojektowało je QIDI. **Nie** zmieniają ani nie douczają modelu wykrywania QIDI. To, jak dobrze wykrywa
> (spaghetti, obce obiekty), zależy od modelu QIDI i od wielu warunków – światła, położenia kamery, koloru
> filamentu, powierzchni stołu – i może się różnić od wydruku do wydruku.

| Moduł | Co się zmienia |
|---|---|
| `ai-libraries` | 02.04 ma program AI bez 153 plików bibliotek Pythona, których potrzebuje. Są pobierane z PyPI i Debiana (numpy, onnxruntime, opencv, pycryptodome, psutil, pydantic-core, websockets, chardet, moduły Pythona 3.9), każdy sprawdzany SHA-256. Do tego ustawienie wykrywania MEDIUM8 w programie AI i autostart AI. |
| `algo-app-gate` | Domyślnie włączony (`--skip algo-app-gate`). W ciemności (światło komory zgaszone) model makaronu zgłasza fałszywy makaron: bierze diody głowicy za makaron (22.11: 3,2 % z 652 ciemnych klatek przy ustawieniu MEDIUM, 0 z 326 jasnych). W usłudze AI klatka o średnej szarości poniżej 22 zamienia się w jednolity ciemnoszary obraz; jasne klatki przechodzą bez zmian. Żaden plik QIDI nie jest zmieniany. W prawdziwym druku przy włączonym świetle przepuszczał normalne klatki (zamieniona została jedna ciemna klatka na starcie); w druku w ciemności jeszcze NIE sprawdzony. |
| `algo-app-malloc` | Domyślnie włączony (`--skip algo-app-malloc`), efekt NIE zmierzony. Ogranicza usługę AI do 2 aren pamięci (`MALLOC_ARENA_MAX=2`), żeby pamięć zwolniona w jednym wątku mogła zająć inny. Typowy zysk od 0 do kilkudziesięciu MB. |
| `algo-app-oom-priority` | Tylko ubezpieczenie, nie zmniejsza zużycia pamięci: gdy drukarce kiedyś zabraknie pamięci, jądro zabija najpierw usługę AI (wraca po 15 s), a nie Klippera ani Moonrakera (`OOMScoreAdjust` +500 dla usługi AI, -300 dla Klippera i Moonrakera; wcześniej wszystkie trzy miały 0). Do tej pory nie było potrzebne. |
| `algo-app-stream-decrypt` | Domyślnie włączony (`--skip algo-app-stream-decrypt`). Gdy druk dochodzi do drugiej warstwy, usługa AI odszyfrowuje model makaronu (44,6 MB) blok po bloku (1 MiB), zamiast chwilowo trzymać trzy całe kopie; dwie minuty po druku oddaje też model. Ten sam klucz i wynik; podmiana tylko wtedy, gdy metoda QIDI wygląda dokładnie jak oczekiwano, a w razie kłopotu działa metoda QIDI. Widziane w prawdziwym druku (24.11.2026): model załadowany w 43 blokach, a po druku usługa spadła z 177 do 135 MB. Czy obniża to najniższą wolną pamięć, NIE jest udowodnione (85 MB w druku 1 h, w zakresie jak dotąd). |

## Profile OrcaSlicer (na komputerze)

Patrz README: profile drukarek „(Tweaked)” z podnoszeniem Z „Normalne” i wyłączaniem wentylatora komory na końcu oraz procesy timelapse `[TL]`.

## Czego nie ma

- Siatka stołu tylko pod pierwszą warstwą (`adaptive-bed-mesh`, w 1.1.0): wycofane po testowym druku 20.11.2026. Makro
  QIDI (KAMP, `klipper-macros-qd/KAMP_Settings.cfg`) samo zawęża siatkę do obiektów w osi X (Y zawsze cała); moduł nie
  umiał czytać plików `.gcode.3mf` z OrcaSlicera, a makro QIDI i tak pomijało przekazany obszar. Zysk (kilka punktów
  pomiaru mniej) nie był wart dodatkowej warstwy nad rozwiązaniem QIDI.
- Stare parkowanie do timelapse / uniesienie przy zdjęciu / czekanie przy powrocie: wycofane, parkowanie robi OrcaSlicer.
- Wybór narożnika i parkowanie po stronie drukarki: z OrcaSlicer niepotrzebne.
- Poprawki Boxa dodajemy tylko dla problemów, które ludzie faktycznie zgłosili (GitHub / Reddit).
- Poprawki Boxa z Valve-Oil dla Max 4 / Plus 5 (zadania czasowe czujnika w dyszy zostające po każdym ładowaniu z Boxa,
  `INIT_RFID_READ` przy starcie, problemy `LOAD_FILAMENT_CONTROL` / `FLOW_STOP`): sprawdzone z kodem 02.04 w Q2, który ma
  starszy kod Boxa i czujnika bez tych części - niepotrzebne. Ich poprawka łączenia z chmurą w Moonrakerze: nie przeniesiona,
  moduł chmury QIDI w Q2 jest skompilowany, a poprawka zależy od jego wnętrza.
- Główny system plików zamontowany z `sync`: skrypt startowy Rockchipa od QIDI (`rockchip.service`) przełącza `/` na
  `sync` na czas konfiguracji pierwszego startu, która w Q2 zawsze się nie udaje (literówka w nazwie RK3308 w skrypcie i
  brak paczek), więc dzieje się to przy każdym starcie. Pomiar na Q2: drobne
  zapisy są dużo wolniejsze (ok. 2,5 ms każdy), ale Klipper i Moonraker zapisują logi w osobnych wątkach, a druk
  2 h 46 min nie miał żadnych problemów z czasem. Zostawione celowo: przy `sync` nic zapisanego nie ginie po wyłączeniu
  drukarki wyłącznikiem albo zaniku prądu (Z-offset w `saved_variables.cfg`, historia, logi).
