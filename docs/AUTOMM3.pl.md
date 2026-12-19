# Automm3: pomiar maksymalnego przepływu i pressure advance

English: [AUTOMM3.md](AUTOMM3.md)

## Co to daje

Drukarka sama mierzy czujnikiem nacisku w głowicy, dla **jednego konkretnego filamentu**:

- **maksymalny przepływ** (mm³/s) – jak szybko dysza nadąża topić ten filament,
- **pressure advance (PA)** dla różnych przepływów – ostrzejsze narożniki, mniej zgrubień przy zwalnianiu.

Sam pomiar niczego w drukarce nie zmienia. Daje liczby, które wpisujesz do profilu filamentu w OrcaSlicerze.

Autorem kodu pomiaru jest Buddman69 ([Automm3AdaptivePA](https://github.com/Buddman69/Automm3AdaptivePA), tylko do użytku własnego). Instalator pobiera go z GitHuba autora. Autor nie ma Q2 i uważa tę wersję za niesprawdzoną. My uruchomiliśmy pomiar raz, na Q2 z firmware 02.04 (SUNLU PETG, 255 °C: 13,5 mm³/s, PA 0,040–0,062). Okienek z pytaniami (opis niżej) nie sprawdziliśmy.

## Kiedy robić

- nowy filament (inna firma albo rodzaj),
- inna temperatura dyszy niż przy poprzednim pomiarze,
- po zmianie dyszy lub hotendu.

Nie trzeba tego robić przed każdym drukiem. Ustawienia modułu są przygotowane dla dyszy **0,4 mm**.

## Instalacja

Moduł jest opcjonalny: odpowiedz „tak”, gdy instalator o niego zapyta, albo dodaj `--with automm3-calibration`. Komputer musi mieć internet.

## Przed pomiarem

1. Drukarka nic nie robi.
2. **Stół jest pusty** – drukarka bazuje osie i opuszcza stół.
3. Filament, który mierzysz, jest załadowany do głowicy.
4. Zostajesz przy drukarce przez cały pomiar (około 12 minut).

## Pomiar

W konsoli Fluidd wpisz:

```
QIDI_CALIBRATE_BED
```

Pojawią się okienka z pytaniami: temperatura dyszy, średnica dyszy, wysokość warstwy i szerokość linii, liczba bloków, liczba punktów przepływu, skala czujnika nacisku. **Ustaw temperaturę swojego filamentu**, a resztę możesz zostawić. Nic się nie grzeje ani nie rusza, dopóki nie naciśniesz **START**.

Chcesz najpierw zobaczyć sam plan? Wpisz `QIDI_CALIBRATE_BED DRY=1`.

To samo jedną komendą, bez okienek:

```
QIDI_AUTO_CALIBRATE_BED TEMP=245
```

Zawsze podawaj `TEMP=`. Bez tego komenda bierze **275 °C**, czyli dla PLA lub PETG o wiele za dużo.

### Co się będzie działo

1. Bazowanie osi, przejazd nad zsyp, stół zjeżdża na wysokość Z200.
2. Grzanie dyszy.
3. Szukanie maksymalnego przepływu nad środkiem stołu.
4. Pomiar pressure advance.
5. Wyłączenie grzania, wytarcie dyszy.

**Na stół spadnie kłąb filamentu („makaron”). To normalne.** Po pomiarze go zabierz. Stół zostaje nisko; następny druk sam ustawi oś Z.

Jeśli dzieje się coś złego (np. filament owija się wokół głowicy), wyłącz drukarkę włącznikiem.

## Wyniki

Na końcu w konsoli pojawi się blok do przepisania:

- `max mm3` – maksymalny przepływ,
- `PA Centre Value` – jedna wartość PA,
- `Adaptive PA Values` – wiersze w kolejności: PA, przepływ, przyspieszenie.

Skopiuj go od razu. Zapisuje się też w `/home/qidi/printer_data/qidi_pa/auto_cal_bed.json`.

## Wpisanie do OrcaSlicera

W ustawieniach filamentu (nie procesu i nie drukarki):

| Pole | Co wpisać |
|---|---|
| Sekcja „Współczynnik przepływu i Pressure Advance” → **Włącz Pressure Advance** | zaznacz |
| **Pressure Advance** | `PA Centre Value` |
| **Włącz adaptacyjne Pressure Advance (beta)** | zaznacz |
| **Pomiary adaptacyjnego Pressure Advance (beta)** | wszystkie wiersze z `Adaptive PA Values`, zamiast tego, co tam było |
| Sekcja „Ograniczenie prędkości przepływu” → **Maksymalna prędkość przepływu** | trochę mniej niż `max mm3`, z zapasem (np. 12 przy zmierzonych 13,5) |

Zapisz profil pod nową nazwą, np. „SUNLU PETG Automm3”. Stary zostaje jako powrót. Po zmianie trzeba pokroić model jeszcze raz.

## Jeśli coś nie wyjdzie

- **Nieznana komenda** – moduł nie jest zainstalowany albo Klipper nie został zrestartowany.
- **Pomiar przerwał się z komunikatem** – dalsze etapy się nie wykonają. Przeczytaj komunikat w konsoli, sprawdź, czy filament swobodnie się podaje i czy dysza nie jest zatkana.
- **Dziwne liczby** – nie wpisuj ich. Powtórz pomiar na suchym filamencie.
