# Trading212 AutoBot

Bot do automatycznego handlu akcjami na Trading 212 (Python, okno Tkinter). Nie wymaga instalowania żadnych bibliotek.

## Jak działa
- **Ustawiasz tylko kwotę do gry.** Bot dzieli ją na 3 części i nigdy nie zainwestuje więcej.
- **Kupno (co 15 min):** skok wolumenu (świeca ≥ 2× średni wolumen z 20 świec) + świeca wzrostowa + cena nad EMA20 + RSI poniżej 72.
- **Sprzedaż (sprawdzana co minutę):** trailing stop 2,5% od szczytu, stop-loss −3,5%, realizacja zysku +6%.
- **Szybki ponowny zakup:** po sprzedaży bot może znów kupić tę spółkę po 15 minutach, jeśli pojawi się nowy sygnał.
- **Dzienny limit straty:** po stracie 5% kwoty bot do końca dnia nic już nie kupuje.
- **Bezpieczeństwo:** bot zarządza tylko pozycjami, które sam otworzył. Twoich innych akcji nie rusza.
- **Dziennik decyzji:** przy każdej spółce widać, dlaczego bot kupił, sprzedał albo ją pominął. Do tego historia transakcji z wynikiem.

## Tryby
1. **Symulacja** (domyślnie): bot liczy i loguje, ale nie wysyła zleceń. Nie potrzebuje klucza API.
2. **Demo:** prawdziwe zlecenia na wirtualnym koncie demo Trading 212.
3. **Prawdziwe pieniądze:** dopiero po przetestowaniu. Wymaga potwierdzenia przy starcie.

## Klucz API
Aplikacja Trading 212 → Ustawienia → API (Beta) → wygeneruj klucz. Klucze do konta demo i do konta prawdziwego są **osobne**.
Daj uprawnienia: konto, portfel i zlecenia. API działa na kontach Invest i ISA.

## Uruchomienie
```
python app.py
```
albo pobierz gotowy `AutoBot.exe` z zakładki **Actions → Artifacts** na GitHubie.

Ustawienia, stan bota i log zapisują się w `%APPDATA%\T212AutoBot`.

## Pliki
```
app.py        okno programu
bot_core.py   API Trading 212, dane cenowe, strategia, silnik
test_bot.py   testy bez internetu
```

## Ograniczenia
- Ceny i wolumen pochodzą z Yahoo Finance (świece 15 min), bo API Trading 212 nie udostępnia notowań.
- Na koncie prawdziwym API Trading 212 obsługuje tylko zlecenia rynkowe (market), więc możliwy jest poślizg ceny.
- Akcje spoza USA wymagają mapowania symbolu, np. `VOW3d_EQ=VOW3.DE`.

## Uwaga
To narzędzie, a nie porada inwestycyjna. Automatyczny handel może przynieść straty. Zacznij od symulacji i konta demo.
