# Pełna aktualizacja z Fluidd (wydanie 1.5.0) - projekt

Status: **odłożone na później** (autor, 05.12.2026). Wydanie 1.5.0 idzie prosto: nowe nazwy plików wydania, instalacja
z komputera i zasada "wszystko albo nic" ze znacznikiem "tylko z komputera" (te dwie rzeczy są zrobione). Reszta
opisu nie ma kodu. Do poprawienia przed powrotem do tematu (przegląd drugiego agenta):

- prośba o drugi przebieg po cofniętym pomoście wraca i pętli się: znacznik w tej samej akcji, osobny dla wydania;
- po zaniku prądu drugi przebieg nie może ruszyć sam przy starcie (okno wznowienia druku);
- "nowy moduł" liczyć dla modułu, nie dla pliku (moduły z samymi bajtami albo bez plików), i także dla modułu, który
  dopiero stał się częścią każdej instalacji (`start-keep-xy`);
- pomost musi nieść też `update-notice`; program ekranu poza `do_install`, kopie i sumy kawałkami, po nieudanej
  kontroli cofnąć także Klippera; sama "działa 60 s" nie wystarczy;
- aktualizator istnieje od 1.4.3, więc pomost dotyczy 1.4.3-1.4.6.
Rozszerza projekt z 28.11.2026 (`2026-11-28-self-update-design.md`).

## Po co
Użytkownik tylko drukuje: klika Install, czeka, ma całe wydanie. Dziś aktualizacja z Fluidd nie dodaje nowych modułów
i nie zmienia programu ekranu, a przy większej zmianie instaluje wydanie w części.

Zasada autora (05.12.2026): instalacja jest jedna, bez wybierania modułów; wyborem są tylko dodatki obok drukarki
(telefon przez ntfy, Tailscale, jądro v6).

## Zasady
Wszystko z projektu z 28.11 zostaje (podpis, tylko na klik, nic przy druku i grzaniu, cofanie, nic po sobie na
drukarce). Zmienia się:

1. **Wszystko albo nic.** Gdy któregoś elementu wydania nie da się zainstalować, aktualizacja nie zmienia niczego i
   mówi, żeby użyć komputera (dziś: instaluje resztę).
2. **Nowy moduł** (pierwszy raz w wydaniu nowszym niż zainstalowane) jest dodawany bez pytań. Moduł starszy, którego
   na drukarce nie ma (pominięty przez `--skip`), nie jest dokładany. Dodatki do wyboru zostają, jak były.
3. **Program ekranu** drukarka składa sama z własnej kopii (niżej). Pliku QIDI w wydaniu nie ma.
4. **Wydanie "tylko z komputera":** znacznik w podpisanym manifeście; drukarka nic nie zmienia. Używany, gdy zmienia
   się podstawa programu ekranu (moduł `screen-program`) albo coś, czego drukarka nie umie.

## Program ekranu
Podstawa to wynik modułu `screen-program` (znana suma, dziś `da4b3c9f...`). Pozostałe moduły podmieniają w niej bajty
w stałych miejscach, bez zmiany długości (plik 90 MB, dziś ok. 11,5 KB różnic).

1. Kopia obecnego programu na dysk (zostaje do końca, jako cofnięcie).
2. Druga kopia: zdjęcie list bajtów zainstalowanej wersji. Musi wyjść dokładnie podstawa.
3. Wpisanie list nowego wydania. Suma musi być taka, jak w manifeście.
4. Zamiana pliku jednym ruchem (rename), restart ekranu.
5. Ekran ma działać bez ponownego startu przez 60 s; inaczej wraca stary plik i ekran startuje jeszcze raz.

Całość na plikach, kawałkami: program nie jest trzymany w pamięci (drukarka ma ok. 225 MB wolnej).
Cokolwiek się nie zgadza w krokach 2-3: nic się nie zmienia, "użyj komputera".
Manifest musi zawierać także listy bajtów z wcześniejszych wydań (dziś tylko zmiany tekstowe).
Po zaniku prądu w trakcie: przy starcie drukarki niedokończona wymiana programu ekranu jest sprawdzana i w razie
potrzeby cofana, także przy gotowym Klipperze.

## Przejście z 1.4.6
Stary program aktualizacji nie umie powyższego. Każde wydanie od 1.5.0 ma dwa komplety plików:

- **pomost** pod starymi nazwami (`q2-update-*`): tylko nowy program aktualizacji; w pliku VERSION numer niższy niż
  wydanie (np. 1.4.9),
- **całość** pod nowymi nazwami (`q2-update2-*`).

Użytkownik 1.4.6: Install → pomost → nowy program sam instaluje całość. Jeden klik. Pomost zostawia prośbę o drugi
przebieg tylko raz (znacznik), żeby po cofnięciu nie kręcił się w kółko. Ktoś, kto pominął kilka wydań, idzie tą samą
drogą. Gdy całość odmówi, drukarka zostaje z nowym programem aktualizacji i resztą po staremu, z komunikatem o
komputerze.

## Sposoby, które rozważono
| Sposób | Cena | Wynik |
|---|---|---|
| A. Rozbudować obecny program aktualizacji | nowy kod do programu ekranu i nowych modułów | **wybrany** |
| B. Drukarka uruchamia pełny instalator z komputera | musiałaby pobierać paczkę QIDI (ok. 245 MB) i budować wszystko u siebie | za ciężkie |
| C. Wydanie zawiera gotowy program ekranu | najprostsze | odpada: to program QIDI, nie wolno go publikować |

## Sprawdzone próbami na komputerze (05.12.2026, kod próbny, nie wchodzi do projektu)
- Zdjęcie dzisiejszych list z dzisiejszego programu daje dokładnie podstawę.
- Prawdziwy starszy program z drukarki autora (przed przełącznikiem Spaghetti): stare listy zdjęte, nowe dodane,
  wynik co do bajtu równy dzisiejszemu. To samo dla programu złożonego według list z 1.4.6.
- Jeden obcy bajt w programie: kontrola sumy to wykrywa.
- Program aktualizacji z 1.4.6 instaluje pomost (4 pliki, restart Klippera) i wykonuje prośbę o drugi przebieg.
  Mówi przy tym "1.5.0 installed" - tego starego tekstu nie zmienimy.
- Drukarka autora (odczyt): 20 GB wolnego dysku, program ekranu 90 690 288 bajtów, uruchamia go `qidi-client`.

## Nie sprawdzone
- Czy prawdziwy systemd uruchomi drugi przebieg po zakończeniu pierwszego.
- Pomost dla wersji 1.4.0-1.4.5.
- Czas składania programu ekranu na drukarce.
- Ekran, który działa 60 s, ale psuje się dopiero po wejściu w którąś stronę: tego kontrola nie złapie.

## Etapy (każdy: test najpierw, potem kod)
1. Wszystko albo nic, znacznik "tylko z komputera", dodawanie nowych modułów.
2. Program ekranu: manifest, składanie na plikach, kontrola ekranu, cofanie, zanik prądu.
3. Pomost w narzędziu wydania.
4. Próby na drukarce autora (tylko za zgodą, z komputerem pod ręką): udana aktualizacja z 1.4.6, celowo zepsuty
   program ekranu (ma wrócić), zanik prądu w trakcie. Bez tego nie ma wydania.
