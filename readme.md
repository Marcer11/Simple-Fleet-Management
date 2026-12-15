# Simple Fleet Management

Webová aplikace pro evidenci vozidel – tankování, spotřeba, servis, pravidelné prohlídky,
upomínky a výdaje. Vznikla jako projekt kurzu Python (Robodream).

- **Web:** FastAPI + Jinja2 šablony, bez JS frameworku (Chart.js pro grafy)
- **Databáze:** MySQL (SQLAlchemy 2, migrace Alembic), pro vývoj i SQLite
- **Konzolová aplikace** (`app/run_cli.py`) zůstává funkční, nové funkce jsou ale jen na webu

## Obsah
- [Funkce](#funkce)
- [Instalace a spuštění](#instalace-a-spuštění)
- [Databáze a migrace](#databáze-a-migrace)
- [Správa uživatelů](#správa-uživatelů)
- [Napojení na Timeline](#napojení-na-timeline) (dohledání pumpy, API pro Timeline)
- [Nasazení na server](#nasazení-na-server)
- [Struktura projektu](#struktura-projektu)
- [Testy](#testy)
- [Backlog](#backlog)

## Funkce

### Rozvržení aplikace
- **hlavní menu**: Přehled, Vozidla, Pneumatiky (entity s vlastním detailem), Tankování, Servis, Výdaje
  (činnosti s nimi), Místa, Statistiky, Výhled a Body (bodové konto); lupa vpravo otevře **hledání**,
  ozubené kolo **Nastavení** se záložkami Účet (jméno, heslo, kalendář, klíče pro Timeline a Google), Paliva,
  Servisní intervaly, Bodové konto (pravidla odečtu) a Kontrola dat
- **výchozí obrazovka (Přehled)**: tlačítko „+ Nový záznam“ s nabídkou (tankování, servis, výdaj, poznámka,
  přezutí, kontrola dezénu, upomínka), upozornění a pod nimi časová osa všech vozidel; filtr časové osy je
  skrytý a zobrazí se po kliknutí na „Filtr“
- **detail vozidla** má záložky: *Přehled* (hlavní čísla, upozornění, souhrn tankování / servisu / výdajů
  a platností / nasazených pneumatik a časová osa), *Údaje* (údaje o vozidle, platnosti, půjčení, aktivace
  a sdílení), *Tankování* (spotřeba podle paliva a všechna tankování), *Servis* (pravidelný servis,
  upomínky, historie), *Výdaje*, *Poznámky*, *Pneumatiky* (na voze, přezutí, kontroly dezénu, poškození)
  a *Statistiky*; v hlavičce je „Upravit“ a nabídka „Zapsat“ s předvyplněným vozidlem
  (včetně Nepojízdné / Opět pojízdné)
- **detail pneumatiky** jen pro čtení (stav, životnost, údaje, historie nasazení, kontroly dezénu,
  poškození); úprava a smazání jsou jen dole ve „Správě pneumatiky“
- **záznamy se otevírají k prohlížení**: tankování, servis, výdaj, poznámka, půjčení, přezutí, kontrola
  dezénu a poškození mají vlastní detail jen pro čtení (`/fuel-records/<id>`, `/services/<id>`…); seznamy,
  časová osa i místa vedou na detail, úprava a smazání jsou dole ve „Správě záznamu“ (jen pro editory)
- **úprava a smazání vždy na jednom místě**: vozidlo ve „Správě vozidla“ (záložka Údaje), pneumatika ve
  „Správě pneumatiky“, záznam ve „Správě záznamu“; smazání je sbalené a formuláře úprav ho nenabízejí
- **Místa** (`/places`): servisy, čerpací stanice a místa výdajů podle názvů zapsaných u záznamů (stejný
  název s jinou velikostí písmen je stejné místo, pumpa se rozlišuje podle adresy); detail místa ukáže
  počet návštěv, útratu, první a poslední návštěvu, rozpis po vozidlech a po letech a všechny návštěvy;
  názvy míst v tabulkách jsou odkazy na detail; ve formuláři servisu a výdaje se nabízí dříve zapsaná místa
- **podstránky a detaily** mají nad nadpisem odkaz zpět („‹ Vozidla“, „‹ Pneumatiky“, „‹ Místa“…);
  tlačítka pro přidání jsou vždy „+ Co“ (+ Tankování, + Servis, + Pneumatika…)
- **názvy vozidel** v tabulkách, přehledech a na časové ose jsou jen značka a model; má-li uživatel v provozu
  víc vozidel stejné značky a modelu, přidá se v závorce rok výroby, a shoduje-li se i rok, SPZ
  (SPZ je vždy v hlavičce detailu vozidla a v seznamu vozidel; exporty CSV mají název se SPZ)
- **tabulky** lze řadit kliknutím na záhlaví sloupce (datum, číslo i text, prázdné hodnoty vždy na konci); řazení se drží v adrese
  stránky (`?sort=`)
- **návrat po úpravě**: z formuláře (přidání, úprava, smazání i Zrušit) se aplikace vrátí na stránku, odkud
  uživatel přišel – seznam zůstane vyfiltrovaný, seřazený a na stejném místě (`?next=`, jen adresy v aplikaci);
  změna filtru nepřidává záznam do historie prohlížeče, takže tlačítko Zpět vede na předchozí stránku
- formuláře jsou bez ukázkových textů a vysvětlivek u polí

### Uživatelé a sdílení
- registrace a přihlášení (heslo hashované PBKDF2, ochrana CSRF, omezení pokusů o přihlášení)
- každý uživatel vidí jen svá vozidla
- **sdílení vozidla** s dalšími uživateli – role *Jen náhled* nebo *Úpravy*
  - vlastník: vše včetně smazání vozidla a správy sdílení, může vozidlo předat jinému uživateli
  - editor: zapisuje tankování, servis, výdaje, upomínky a upravuje údaje vozidla
  - čtenář: jen prohlíží
  - uživatel, se kterým je vozidlo sdíleno, může sdílení sám ukončit

### Vozidla
Druh (auto / motorka / přívěs), značka, model, rok výroby, palivo a alternativní palivo (benzín, nafta, LPG, CNG,
elektřina – formulář tankování pak nabízí jen paliva těchto druhů a u vozidla bez tankování předvyplní
hlavní palivo), objem motoru (cm³), výkon (kW, v detailu i v koních), barva (+ barva pro zobrazení), SPZ, VIN, poznámka, datum, cena a stav
tachometru při nákupu a prodeji (ztráta hodnoty, najeto za dobu vlastnictví), rozměry pneumatik dle TP (jen údaj
u vozidla), aktivní/neaktivní.
**Přívěs** (nákladní, skříňový, karavan, na motorku, na auto, na loď, jiný; jedna nebo dvě nápravy) má stejné
údaje jako vozidlo kromě paliva, motoru a tachometru: servis, STK a další výdaje, upomínky, pneumatiky,
poznámky, nákup / prodej i půjčení; nemá tankování (záložka, nabídka „Zapsat“, formulář ani import tankování ho
nenabízí) a u jeho záznamů (servis, výdaj, přezutí, kontrola dezénu…) se km nezadávají – pole se po výběru
přívěsu skryjí; přehled a statistiky přívěsu jsou bez spotřeby a km; univerzální intervaly jen na km se na přívěs
nepoužijí. Druh vozidla (i počet náprav) nejde změnit, dokud jsou na něm nasazené pneumatiky, a vozidlo
s tankováním nejde změnit na přívěs. Vozidlo s datem prodeje se mezi aktivními nezobrazuje (zapsáním prodeje se deaktivuje).
Seznam vozidel ve výchozím stavu ukazuje všechna vozidla seřazená podle posledního záznamu (sloupec „Poslední
záznam“, záložka „Jen aktivní“), dále tachometr, spotřebu, náklady za rok, sloupec „Info“ s ikonami a stav
(aktivní / neaktivní / prodáno / vráceno); vlastník je až v detailu vozidla. Sloupec „Info“ ukazuje ikony
nasazených pneumatik, dálniční známky, vozidla v servisu (nevyzvednuto) a upozornění (servisní intervaly,
upomínky, pneumatiky – oranžová = blíží se, červená = po termínu, v nápovědě seznam). Ikona dálniční
známky podle výdajů s platností: zelená = platí (v nápovědě do kdy), oranžová = končí do týdne, šedá =
vypršela nebo platí až od budoucího data; navazující známka koupená dopředu platnost prodlužuje.
**Nepojízdné** vozidlo (např. mezi poruchou a servisem) se zapisuje poznámkou typu „Nepojízdné“ (text = důvod);
končí poznámkou „Opět pojízdné“ nebo zápisem vyzvednutí ze servisu. Obě poznámky jsou v detailu vozidla jako rychlé
tlačítko. Nepojízdné vozidlo má v přehledu vozidel i v detailu červený štítek (v nápovědě od kdy a proč), v API položku
`out_of_order`; v časové ose je u konce nepojízdnosti, jak dlouho trvala.
Smazání vozidla je schované dole ve formuláři úprav.

### Půjčená vozidla
- vozidlo lze označit jako **půjčené** (formulář vozidla skryje údaje o nákupu a prodeji, ukáže pole
  „Koho auto je“ – půjčovna / od koho, a po založení rovnou nabídne zápis půjčení); „Koho auto je“ se
  zobrazuje v detailu vozidla, v názvu půjčení a vrácení na časové ose a předává se v API (`lender`)
- **půjčení** (opakovaně u stejného vozidla): půjčeno od – do, kilometry při půjčení
  a vrácení (najeto), půjčovné v libovolné měně (převod kurzem ČNB), poznámka; 0 km je platný stav
- u půjčení lze zadat i čas půjčení a vrácení; bez času se vrácení řadí na konec dne (po tankování téhož dne)
- půjčení a vrácení jsou na časové ose jako dvě události (vrácení s počtem dní a najetými km); v detailu
  vozidla je sekce „Půjčení“ a tlačítko „Půjčení“
- **vrácené vozidlo je neaktivní** (poslední půjčení skončilo); novým půjčením je znovu aktivní
- **půjčovné je v nákladech** – přehled (náklady za rok), seznam vozidel, statistiky vozidla i všech vozidel
  (samostatný sloupec a řada v grafu měsíčních nákladů); tankování půjčeného auta je ve spotřebě, nákladech
  i v grafu cen paliva jako u ostatních vozidel
- v grafu ujetých kilometrů všech vozidel lze půjčená auta skrýt / zobrazit (barvy ostatních vozidel se nemění)

### Poznámky a časová osa
- **poznámky k vozidlu** s datem, časem a stavem tachometru (uloženo do garáže, půjčeno, nehoda…);
  stav tachometru se kontroluje proti ostatním záznamům v čase – stejný stav v různé dny je povolený
- **časová osa** (na výchozí obrazovce a v detailu vozidla; `/timeline` přesměruje): tankování, servis,
  výdaje, pneumatiky, poznámky, nákup a prodej v jednom seznamu po měsících, filtr podle vozidla, období
  a druhu události; každá událost má barvu a **ikonu** (tankování, servis, STK, výdaj, pojištění,
  dálniční známka, parkování, pneumatiky, kontrola dezénu, poškození, nehoda, garáž, půjčení…) a zabírá
  jeden řádek + zkrácený detail (kliknutím se zobrazí celý)
- **poznámka u záznamu** (tankování, servis, výdaj, půjčení, přezutí, kontrola dezénu, upomínka) se ukazuje
  jen v detailu toho záznamu – ne v tabulkách, přehledech ani na časové ose (exporty CSV ji obsahují);
  záznamy typu Poznámka jsou na časové ose dál

### Tankování
- datum, čas, tachometr, palivo, množství (l / kWh / kg), cena za jednotku **nebo** celková cena
  (druhá se dopočítá), měna, platba, stanice, poznámka
- **automatický převod cizí měny** kurzem ČNB ke dni tankování; když ČNB není dostupná,
  aplikace si vyžádá ruční kurz (nikdy neuloží cizí cenu jako Kč)
- **výpočet spotřeby** metodou „plná–plná“ – zvlášť pro každý druh paliva (LPG/benzín),
  příznak „vynechané tankování“ úsek vyřadí; po úpravě či smazání se vše přepočítá
- kontrola, že stav tachometru odpovídá chronologii
- **dohledání pumpy z aplikace Timeline** – tlačítko „Načíst pumpu“ podle data a času tankování
  doplní název a adresu stanice ze záznamů polohy (viz [Napojení na Timeline](#napojení-na-timeline));
  když pumpa (název nebo adresa) při zápisu chybí, **doplní se automaticky** – viz níže
- **výběr pumpy v okolí** – tlačítko „Vybrat pumpu“ podle polohy telefonu ukáže pumpy do 3 km (u elektřiny
  nabíjecí stanice) seřazené podle vzdálenosti: stanice z Google Places a pumpy, kde už jste tankovali
  (štítek „Tankováno 5× · naposledy … · cena“); přepnout jde na mapu (Google Maps). U vlastní pumpy se vyplní
  název a adresa tak, jak je zapisujete (v Místech se nerozdělí), u nové podle Googlu (bez „Česko“).
  K tankování se uloží **Google Place ID a poloha pumpy** – vlastní pumpy se s Googlem párují jen přes
  Place ID, ne podle adresy; ručním přepsáním pumpy se Place ID zruší. Place ID a polohu ukládá i dohledání
  z Timeline (pole `google_place_id`, `lat`, `lng` v odpovědi `/api/fuel-stop`). Poloha telefonu jde jen
  přes server do Google Places, neukládá se ani neloguje
- filtrování (vozidlo, období, palivo) a export do CSV
- **import z CSV** (Tankování → Import CSV): sloupce `datum; čas; cena; měna; množství; tachometr; pumpa;
  palivo; platba; částečně` (oddělené středníkem, záhlaví nepovinné, UTF-8 i Windows-1250)
  - datum jako číslo z Excelu (46193), `24.11.2026` nebo `2026-11-24`; čas jako zlomek dne (0,7319) nebo `17:34`
  - cena za litr nebo celková (volí se při importu), prázdná měna = CZK, platba DKV = Tankovací karta,
    Hotově = Hotovost; částečně `1` = nedotankováno do plna
  - pumpa (i s adresou) se u každého tankování dohledá v Timeline, jinak se použije pumpa ze souboru bez adresy
  - nejdřív náhled (chybné řádky, už zapsaná tankování se stejným časem a tachometrem se přeskočí), pak uložení
- **vlastní seznam paliv** (Nastavení → Paliva): nově zadané palivo se uloží do nabídky; každé palivo má
  *druh* (benzín, nafta, LPG, CNG, elektřina), podle kterého se počítá spotřeba a určuje jednotka –
  Natural 95 i Verva 100 jsou benzín; přejmenování se promítne i do zapsaných tankování
- palivo lze navázat na **značky pump** (Verva 100 → ORLEN, V-Power → Shell, i víc značek);
  (výběr zaškrtnutím z pump, kde se tankovalo, a známých značek, další lze dopsat); formulář tankování pak
  u dané pumpy nabízí jen její paliva a paliva bez omezení a tankování paliva u jiné pumpy nejde uložit
- **přehled čerpacích stanic** (Místa → Čerpací stanice) – značka (podle názvu stanice) → jednotlivé
  stanice podle adresy, počet tankování, množství, útrata, průměrná cena za litr; stará adresa
  `/fuel-records/stations` přesměruje
- **API pro Timeline** – Timeline si načítá tankování vozidla podle SPZ do výdajů výletů

### Servis, pravidelný servis, upomínky
- servisní záznamy (místo, cena v libovolné měně) – **více položek najednou** (olej, brzdy, STK, …
  zaškrtnutím, vlastní položky čárkou); pravidelný servis se počítá i od servisu, kde byla jeho položka
  jednou z více
- **předání a vyzvednutí** ze servisu: datum, čas a km při předání i vyzvednutí – v seznamu servisu je vidět,
  jak dlouho bylo vozidlo v servisu a kolik s ním servis najel; v časové ose je vícedenní servis jako
  předání a vyzvednutí (vyzvednutí bez času na konci dne); zaškrtnutím „Vozidlo je zatím v servisu“ se vozidlo
  označí jako v servisu (ikona v přehledu vozidel, štítek v detailu) do zapsání vyzvednutí
- **pravidelný servis** – časový a/nebo kilometrový interval od posledního servisu daného typu;
  upozornění, když zbývá méně než 10 % intervalu, nebo po termínu
- **pojistné plnění** u servisu i výdaje: nenápadné zaškrtávátko „Uplatněna pojistka“ u ceny zobrazí pole
  pojišťovna, číslo pojistky, číslo pojistné události a částka uhrazená pojišťovnou (celá cena nebo jen část);
  do nákladů ve statistikách, přehledech a na časové ose se počítá jen to, co zůstalo na majiteli
- **univerzální servisní intervaly** (`/service-intervals`, Servis → Servisní intervaly) – platí pro všechna
  vozidla uživatele (volitelně jen auta, motorky nebo přívěsy), pokud u vozidla není interval stejného typu
  nastaven jinak; vypnutý interval vozidla univerzální interval u vozidla vypne; nabídnou se doporučené
  (olej, filtry, brzdová kapalina, rozvody, STK, klimatizace); u sdíleného vozidla platí intervaly vlastníka
- **upomínky** podle data a/nebo tachometru, jednorázové i opakované (denně–ročně, po X km),
  nastavitelný předstih upozornění
- upozornění se zobrazují na přehledu a v detailu vozidla a po uložení každého záznamu

### Pneumatiky (`/tires`)
- vlastní stránka v menu: co je teď na kterém vozidle, sklad všech pneumatik s filtrem
  (stav, typ, auto / motorka / přívěs, vozidlo), historie přezutí a poškození; sloupec „Kde je“ ukazuje ikonu
  (vozidlo, sklad, vyřazeno) s jedním řádkem textu, podrobnosti jsou v bublině po najetí myší; název pneumatiky
  je bez typu (ten ukazuje ikona) a bez disků
- **pneumatika** = jedna guma, pár nebo sada (počet kusů) – patří uživateli, ne vozidlu, takže ji lze
  nasazovat na různá vozidla; pro auto, motorku, nebo přívěs (ikona v seznamu i detailu; na vozidlo jiného
  druhu ji nelze nasadit a přezutí nabízí jen pneumatiky pro daný druh vozidla); typ (letní / zimní / univerzální), výrobce a model, rozměr, rok výroby
  a DOT, alu / plechové disky / bez disků, dezén při nákupu, vlastní minimum dezénu (např. vyšší u motorky;
  prázdné = zákonné), místo uložení;
  cena nákupu se uloží a volitelně zapíše jako výdaj „Pneumatiky“ k vybranému vozidlu
- **název pneumatiky** je všude jen výrobce a model – typ (letní / zimní / univerzální) ukazuje ikona,
  v čistém textu (výběry, časová osa, hlášky) značka ☀ / ❄ / ☀❄
- **vyřazení** ve „Správě pneumatiky“ (ne v úpravě údajů): celá sada nebo jen některá kola – nasazená kola
  se vyberou (LP, PP, LZ, PZ, R; u motorky P / Z) a sundají z vozidla, zbytek sady zůstane na voze (např. jen
  zadní náprava); kusy ze skladu se zadají počtem; datum, tachometr a důvod (nabídka Prodej, Poškození,
  Opotřebení, Jiné + dříve použité); vyřazení nasazených kol je v přehledu přezutí a na časové ose jako
  „Vyřazení pneumatik“; když nezbude žádný kus, je pneumatika vyřazená; vyřazení jde zrušit (kola se
  vrátí na vozidlo, kusy do skladu)
- **Teď na vozidlech** (přehled pneumatik i souhrn vozidla): pneumatika jednou s ikonou typu a zkratkou kol
  – všechna kola bez zkratky, náprava P / Z, kola LP, PP, LZ, PZ, rezerva R (např. „PP Z“); přívěs
  s jednou nápravou L / P / R
- **přezutí** na vozidle doma nebo v servisu (v servisu = servisní záznam „Přezutí pneumatik“ s cenou):
  pneumatiky se nasazují na pozice (všechna kola, přední / zadní náprava, jednotlivé kolo, rezerva);
  nasazení na obsazenou pozici původní pneumatiku sundá – při výměně jen předních zůstane zbytek sady
  vzadu; nasazením na jiné vozidlo se pneumatika z původního sundá; při sundání lze zapsat dezén
  **každého kola zvlášť** (pro zákonné minimum se hlídá nejmenší hodnota);
  stav tachometru se kontroluje proti ostatním záznamům; smazat lze přezutí, z něhož ještě nic
  nebylo sundáno (vše se vrátí, jak bylo)
- **nákres vozidla** při přezutí – kola obarvená podle typu pneumatik; kliknutím na kolo se zobrazí, co na
  něm je, pole pro dezén a výběr pneumatiky k nasazení na kolo, nápravu nebo všechna kola
- **auto / motorka** (nastavuje se u vozidla): motorka má jen přední a zadní kolo a nedostává upozornění
  na zimní pneumatiky; v přehledu a seznamu vozidel je ikona druhu vozidla a typu nasazených pneumatik
  u SPZ (letní ☀, zimní ❄, univerzální = napůl vločka a slunce)
- **přívěs**: s jednou nápravou má levé a pravé kolo a rezervu (pozice obě kola / levé / pravé / rezerva, nákres
  s ojí), tandem má dvě nápravy jako auto; přezutí, kontrola dezénu a vyřazení kol se zapisují bez km
  (najeto a opotřebení se proto u pneumatik přívěsu nepočítá); upozornění na zimní pneumatiky platí i pro přívěs
- **kontrola dezénu** – průběžné měření během roku na obrazovce s nákresem vozidla, kde se ke každému
  kolu zapíše hloubka (u kola je vidět i poslední naměřená hodnota); kontroly jsou na časové ose
- **poškození** (pozice, popis, cena opravy jako výdaj k vozidlu, na kterém pneumatika byla)
- **životnost**: najeto (i přes více vozidel), počet nasazení a doba na voze, stáří, dezén,
  opotřebení na 1000 km a odhad km do minima – vlastního, jinak zákonného (letní 1,6 mm, zimní
  a univerzální 4 mm, pneumatiky pro motorku 1,6 mm),
  náklady na 1000 km; opotřebení se počítá z dezénu při nákupu a posledního měření (kontrola nebo sundání,
  nejmenší hodnota z kol, nejméně 3 000 km mezi měřeními)
- **upozornění v přehledu pneumatik** („Pozor na“): dezén pod minimem (vlastním nebo zákonným), blížící se konec vzorku
  (méně než 5 000 km, i s odhadem v měsících podle průměrného nájezdu vozidla), stáří ≥ 6 let;
  typ pneumatik je všude jen jako ikona
- **upozornění na zimní pneumatiky**: od 15. 10. a v období 1. 11. – 31. 3. u aktivních aut,
  která mají nasazené letní pneu
- přezutí a poškození jsou i na časové ose

### Výdaje a statistiky
- ostatní výdaje (dálniční známka, pojištění, mytí, mýtné, …) s místem (myčka, parkoviště…),
  převodem měny a exportem CSV
- **platnost výdaje** (dálniční známka, pojištění, …) – u dálniční známky stačí zvolit typ
  (roční / 30denní / 10denní / jednodenní) a konec platnosti se dopočítá; aplikace založí
  upomínku konce platnosti, při zápisu nové známky tu starou uzavře a v detailu vozidla
  ukazuje, do kdy známka platí (odkaz „Obnovit“)
  - eDálnice veřejné API pro ověření platnosti nemají, platnost se proto počítá z nákupu
- **období statistik** (vozidla i všech vozidel) se vybírá ve výběru: posledních 12 měsíců, jednotlivé roky,
  celá historie nebo vlastní rozsah od–do (pole od–do se ukážou po volbě „Vlastní rozsah…“)
- statistiky vozidla: náklady (palivo / servis / výdaje), náklady na km, ujetá vzdálenost,
  průměrná spotřeba, grafy nákladů, spotřeby a ceny paliva (každé tankování)
- **přehledy ve statistikách** (vozidla i všech vozidel, pro zvolené období): *Po letech* (ujeto, palivo,
  servis, výdaje, celkem, Kč/km, natankované litry, průměrná cena za litr), *Kam jdou peníze* (palivo,
  servis, výdaje podle kategorie, půjčovné s podílem), *Servis podle typu* (kolikrát a za kolik; u servisu
  s více položkami je cena rozdělená rovným dílem), *Tankování* (průměrné množství a útrata, nejlevnější /
  nejdražší palivo, největší tankování, nejnižší / nejvyšší spotřeba) a *Nejčastější místa*
- **přehled** (výchozí obrazovka) ukazuje letošní náklady, ujeté km, náklady na km a počet tankování
- **náklady a najeté km po měsících nebo po letech** (přepínač u grafu, i v tabulce) za celé zvolené období;
  období delší než 36 měsíců se otevře po letech
- **vývoj najetých kilometrů** ve statistice vozidla: stav tachometru v čase (ze všech záznamů se stavem
  tachometru) a najeto po měsících (lineárně mezi zápisy); graf kilometrů (u vozidla i u všech vozidel)
  lze přepnout mezi „od nuly“ (najeto od začátku období) a skutečným stavem tachometru; body grafu jsou i nákup
  a prodej vozidla (datum + km, v popisku bodu „Nákup / Prodej vozidla“) – 0 km je platný stav (nové vozidlo),
  prázdné pole znamená neznámý stav a bod se nevytvoří
- **spotřeba podle druhu paliva** – v detailu i statistikách vozidla: hlavní a alternativní palivo
  (např. benzín a LPG) zvlášť, v rámci druhu rozpad na konkrétní paliva (Natural 95 / 98) a natankované
  množství; benzín i LPG lze zapsat ve stejný čas a při stejném stavu tachometru, AdBlue apod.
  (palivo bez druhu) spotřebu neovlivní
- v detailu vozidla: jak často se tankuje (průměrný počet dní a km mezi tankováními)
  a kolik se průměrně najezdí za rok
- **statistiky všech vozidel** (`/stats`): souhrn a tabulka po vozidlech (včetně km za rok a četnosti
  tankování), měsíční náklady, ujeté km od začátku období (porovnatelné i u aut s velmi rozdílným
  tachometrem) a cena paliva u každého tankování – graf ceny má přepínač **Vše / Jen tuzemské** (tankování
  placená v Kč; výchozí Vše), stejně jako ve statistikách vozidla; u vozidla bez tankování v cizí měně
  se přepínač neukazuje

### Výhled na 12 měsíců (`/forecast`)
- samostatná stránka s **odhady** (ve statistikách ani v přehledech nejsou): termíny a náklady po měsících na
  12 měsíců dopředu, pro všechna vozidla v provozu nebo jedno vybrané
- **nájezd** z posledního roku (stačí 60 dní záznamů, jinak z celé historie), **palivo** podle nákladů na km
  (u vozidla bez km podle průměrné měsíční útraty); přívěs palivo ani km nemá
- **servis podle intervalů**: termín podle času, nebo podle km přepočtených nájezdem na datum (co nastane
  dřív, odhad podle km je označený „≈“); intervaly se v horizontu opakují; cena = průměr posledních tří
  servisů stejného typu u vozidla (u servisu s více položkami rovným dílem), jinak u ostatních vozidel
- **upomínky** s datem nebo km (měsíční a roční se opakují), **obnova platností** (roční dálniční známka,
  pojištění, daň… – platnosti od 150 dní, podle poslední ceny) a **konec vzorku pneumatik** podle opotřebení
- graf a tabulka po měsících, seznam termínů s odhadem ceny a tabulka „Z čeho odhad vychází“

### Kalendář (iCal)
- v **Nastavení → Účet → Kalendář** si každý uživatel vytvoří vlastní **tajnou adresu** (`/calendar/<klíč>.ics`)
  se všemi vozidly, která v evidenci vidí (vlastní i sdílená, jen v provozu) – k odběru v Google, Apple nebo
  Outlook kalendáři; adresa jde kdykoli vytvořit znovu (stará přestane platit) nebo zrušit
- obsahuje jen **pevné termíny** (žádné odhady podle km): pravidelný servis podle času, upomínky s datem,
  konce platností výdajů (dálniční známka, pojištění…) a vrácení půjčeného vozidla; celodenní události
  s připomenutím v 9:00 (u upomínek tolik dní předem, kolik mají nastaveno)

### Kontrola dat (Nastavení → Kontrola dat, `/data-check`)
- nesrovnalosti v záznamech vozidel s odkazem na záznam k opravě: tachometr jdoucí pozpátku (starší data
  z doby před kontrolou při ukládání), velký skok tachometru, podezřelá spotřeba (pod polovinou / nad
  dvojnásobkem obvyklé), podezřelá cena za jednotku (o víc než 40 % mimo okolní tankování), možná
  duplicita tankování, záznam v budoucnosti, před nákupem nebo po prodeji, nevyzvednutý servis (30 dní),
  nevrácené půjčení (60 dní), chybějící tankování (úsek víc než 3× delší než obvykle), poslední tankování
  ne do plna, pneumatiky na vozidle mimo provoz, vozidlo v provozu přes půl roku bez záznamu a pumpa,
  kterou se ani za týden nepodařilo doplnit z Timeline
- jedna chyba tachometru se hlásí jednou (další kontroly počítají s nejvyšším dosavadním stavem)
- **„Není chyba“**: hlášení, které je v pořádku (drahé tankování v cizině, servisní historie od předchozího
  majitele před nákupem…), jde skrýt – jednotlivě nebo zaškrtnutím více najednou; příště se nezobrazí.
  Skrytí platí pro vozidlo (vidí ho všichni, se kterými je sdílené) a smí ho udělat jen kdo do vozidla
  zapisuje; záložka „Není chyba“ ukazuje skrytá hlášení (kdo a kdy) a tlačítko „Zobrazit znovu“.
  Hlášení se objeví znovu, když se změní datum záznamu (klíč = druh hlášení, záznam a datum)

### Hledání (`/search`)
- lupa v horní liště: vozidla (značka, model, SPZ i bez mezer, VIN, poznámka, od koho), tankování (pumpa,
  adresa, poznámka), servis a výdaje (typ, místo, popis, poznámka, pojišťovna, číslo pojistky a události),
  poznámky, upomínky, půjčení, pneumatiky (výrobce, model, rozměr, DOT, místo uložení), poškození pneumatik,
  přílohy (název, popis) a bodové konto; jen v datech, která uživatel vidí, nejvýše 30 nejnovějších ve skupině

### Přílohy
- fotky (JPEG, PNG, WebP) a PDF k **vozidlu** (TP, pojistka, kupní smlouva – záložka Údaje), ke každému
  **záznamu** (tankování, servis, výdaj, poznámka, půjčení, přezutí, kontrola dezénu, poškození – v detailu
  záznamu) a k **pneumatice**; u tankování, servisu, výdaje, poznámky a půjčení i rovnou ve formuláři
- fotky se **zmenší** na 2 560 px delší strany (doklady zůstanou čitelné), otočí podle EXIF a uloží **bez
  metadat** (EXIF, poloha GPS); PNG zůstane PNG, ostatní JPEG; k fotce se uloží náhled; HEIC neumíme
  (iPhone při nahrání z prohlížeče obvykle posílá JPEG); nejvýše `ATTACHMENT_MAX_MB` (20 MB) na soubor
  a 10 souborů najednou
- soubory leží na disku serveru (`ATTACHMENTS_DIR`, výchozí `data/attachments`, mimo git) pod náhodným
  názvem a vydává je jen aplikace **po přihlášení**: přílohy vozidla a jeho záznamů vidí ten, kdo vidí
  vozidlo (vlastník a sdílení), přidává a maže vlastník a editor; přílohy pneumatik jen vlastník pneumatik
- smazáním přílohy, záznamu nebo vozidla se smažou i soubory; záznam přesunutý k jinému vozidlu si
  přílohy nese s sebou

### Bodové konto (`/points`)
- každý uživatel eviduje **jen svoje body** (ostatní je nevidí): zápis bodů (datum zápisu / právní moci,
  datum přestupku, popis, propojení s pokutou) a ruční odečet (např. **školení bezpečné jízdy**)
- body jde zadat rovnou u výdaje **Pokuta** (pole „Body do mého bodového konta“) – zapíšou se tomu, kdo
  výdaj ukládá; 0 zápis u pokuty zruší; smazáním výdaje body nezmizí
- přehled jen pro čtení (stav konta, historie s průběžným stavem, datum dalšího **automatického odečtu** a možnost školení
  (jednou za kalendářní rok, nejvýše 10 bodů, žádný zápis za 6 bodů)); záznam se přidává tlačítkem
  „+ Záznam“, úprava a smazání přes „Upravit“ v historii
- **pravidla jsou měnitelná** v **Nastavení → Bodové konto** (`/point-rules`) (pro případ změny zákona): hranice bodů (12), automatický odečet po N měsících
  od posledního zápisu bodů (12) o D bodů (4, opakovaně, dokud body zbývají) a odečet za školení (4)

### Instalace jako aplikace (PWA)
Na mobilu i v desktopovém Chrome/Edge lze aplikaci „nainstalovat“ (vyžaduje HTTPS). V **Nastavení → Účet**
je tlačítko „Nainstalovat aplikaci“ (když ho prohlížeč nabídne) a návod pro Android, iPhone a počítač.
Manifest má ikony (i maskovatelnou), screenshoty pro instalační dialog a zkratky na ikoně (tankování,
servis, výdaj, vozidla). Widgety na plochu Androidu webová aplikace neumí (manifest `widgets` funguje jen
ve Windows 11); šlo by to jen přes nativní obal aplikace (např. Trusted Web Activity) s vlastním widgetem.

## Instalace a spuštění

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows  (Linux: source .venv/bin/activate)
pip install -r requirements.txt

cp .env.template .env             # vyplňte DB_* a SECRET_KEY
alembic upgrade head              # vytvoří / aktualizuje tabulky
python app/run_web.py             # http://127.0.0.1:8000  (--reload pro vývoj)
```

Pro rychlé vyzkoušení bez MySQL stačí v `.env` nastavit `DATABASE_URL="sqlite:///fleet.db"`.

Konzolová aplikace: `cd app && python run_cli.py`

## Databáze a migrace

Schéma spravuje **Alembic** (`app/migrations/versions`). Původní `database.sql` byl nahrazen
migracemi – první migrace vytváří tytéž tabulky, ale jen pokud ještě neexistují, takže
`alembic upgrade head` lze spustit i na databázi založené ručně z původního `database.sql`.

Změny schématu oproti původní databázi:
- nové tabulky `users`, `vehicle_shares`, `service_records`, `service_intervals`, `reminders`, `expenses`
- `vehicles.owner_id` – vlastník vozidla
- SPZ a VIN už nejsou globálně unikátní (stejné auto mohou evidovat různí uživatelé)

Nová migrace po změně modelů: `alembic revision --autogenerate -m "popis"`, výsledek zkontrolujte.

## Správa uživatelů

```bash
python app/manage.py create-user                 # nový uživatel
python app/manage.py list-users
python app/manage.py set-password <email>
python app/manage.py assign-orphans <email>      # vozidla bez vlastníka -> uživatel
python app/manage.py deactivate-user <email>
python app/manage.py recalculate-consumption     # přepočet spotřeby (spouští se při každém deployi)
python app/manage.py lookup-stations             # doplnění chybějících pump z Timeline (jinak denně samo)
python app/manage.py backfill-place-ids <email>  # Place ID ke starším tankováním z Timeline (i tlačítkem)
```

**Po migraci existující databáze** nemají stará vozidla vlastníka a na webu nejsou vidět.
Zaregistrujte se (nebo `create-user`) a spusťte `assign-orphans <váš e-mail>`.
Totéž platí pro vozidla založená v konzolové aplikaci.

Registraci přes web lze vypnout: `ALLOW_REGISTRATION=false`.

## Napojení na Timeline

Aplikace Timeline (běží na stejném serveru) zná podle záznamů polohy, u které pumpy uživatel byl.
- v `.env` nastavte `TIMELINE_URL` (např. `http://127.0.0.1:5000`); prázdné = funkce vypnutá
- každý uživatel si v Timeline vygeneruje API klíč (Správa → Účet a zabezpečení → API klíč)
  a uloží ho v **Nastavení → Účet**; klíč se zobrazuje jen zkráceně
- dotaz jde přes server aplikace (`/fuel-records/timeline-stop`), klíč se do prohlížeče
  nedostane; klíč ani poloha se nelogují, timeout 5 s, výpadek Timeline neblokuje uložení

### Výběr pumpy v okolí (Google Places)
- klíče si každý uživatel uloží v **Nastavení → Účet → Dohledání pump** (vedle klíče Timeline); zobrazují se
  jen zkráceně a nelogují se
- **Google Places**: klíč s povoleným **Places API (New)**, zůstává jen na serveru (jde v hlavičce, ne v URL;
  v Google Cloud doporučeno omezit na IP adresu serveru); bez klíče se tlačítko „Vybrat pumpu“ neukazuje
- **Google Maps** (volitelné, mapa): klíč pro **Maps JavaScript API**; posílá se do prohlížeče (Google ho
  vyžaduje v adrese skriptu), proto ho omezte na doménu (HTTP referrer, např. `https://fleet.martinc.cz/*`)
  a jen na Maps JavaScript API; bez něj je jen seznam (podmínky Googlu nedovolují zobrazit výsledky Places
  na jiné než Google mapě)
- jedno hledání = jeden dotaz Nearby Search (Pro) – při běžném tankování se vejde do měsíčního kreditu zdarma
- **Place ID ke starším tankováním**: tlačítko „Doplnit Place ID ke starším tankováním“ (v téže kartě, s klíčem
  Timeline) se pro každé tankování s pumpou, které uživatel zapsal (u starých bez autora: na jeho vozidlech),
  zeptá Timeline; Place ID a poloha se uloží, jen když Timeline v tu dobu ukáže pumpu se stejným názvem nebo
  značkou. Prověřené tankování se už znovu nezkouší; běží po dávkách (cca 20 s na kliknutí), ručně
  `python app/manage.py backfill-place-ids <email>`

### Automatické doplnění pumpy
- nové tankování bez názvu nebo adresy pumpy, které zapíše uživatel s uloženým klíčem Timeline, se označí
  k dohledání (starší tankování a import z CSV ne – import pumpy dohledává už v náhledu)
- **jednou denně** (ve 4:15 místního času serveru, úloha na pozadí webové aplikace) se pro označená tankování
  zkusí pumpu v Timeline najít klíčem toho, kdo tankování zapsal; doplní se jen chybějící název / adresa
- zkouší se **7 dní**; pak se tankování ukáže v **Kontrole dat** jako „Pumpa nedohledána“ (doplňte ručně,
  nebo označte „Není chyba“); ruční doplnění pumpy dohledávání ukončí; v detailu tankování je stav vidět
- výpadek Timeline nevadí (zkusí se další den), neplatný klíč se přeskočí; loguje se jen počet
- ručně: `python app/manage.py lookup-stations`; úlohu na pozadí vypne `BACKGROUND_JOBS=0` v `.env`
  (např. když běží víc instancí aplikace a stačí jedna, nebo když se raději spouští cronem)

### API pro Timeline (tankování do výdajů výletů, seznam vozidel)

Opačným směrem si Timeline z evidence načítá tankování vozidla podle SPZ a seznam vozidel.
Popis pro volající stranu (parametry, ukázky odpovědí, význam položek) je v [docs/api.md](docs/api.md).
- uživatel si v **Nastavení → Účet → API klíč pro Timeline** vygeneruje klíč (`fk_…`); ukáže se jen jednou,
  v databázi je uložen jen jeho SHA-256; „Vygenerovat nový“ starý zneplatní, „Zrušit“ ho smaže
- Timeline běží na stejném serveru, volá tedy přímo `http://127.0.0.1:8000/api/refuels`

```
GET /api/refuels?plate=1AB2345&from=2026-07-10T06:00:00&to=2026-07-15T20:00:00&context=full
Authorization: Bearer fk_…
```
- `plate` – SPZ, porovnává se bez mezer (i uvnitř) a velkými písmeny; vozidlo musí uživatel
  vlastnit nebo ho mít sdílené (pokud má stejnou SPZ víc vozidel, přednost má aktivní)
- `from`, `to` – místní čas bez časové zóny (samotné datum v `to` = celý den)
- `context=full` – navíc tankování od posledního tankování do plna před `from` a do prvního
  tankování do plna po `to` (včetně částečných mezi nimi)
- vrací všechna tankování vozidla (ať tankoval kdokoli) vzestupně podle času:
  `id`, `time`, `odometer`, `quantity`, `unit`, `fuel_type`, `price_total` + `currency` (původní měna),
  `price_czk`, `full`, `station_name`, `station_address`, `fueled_by` (jméno uživatele, který záznam
  zapsal; u záznamů před touto verzí `null`)
- chyby jako `{"error": "…"}`: 401 chybějící/neplatný klíč, 404 vozidlo nenalezeno nebo bez přístupu,
  400 špatné parametry

```
GET /api/vehicles?status=active
Authorization: Bearer fk_…
```
- stejný klíč; `status=active` (výchozí) jen aktivní vozidla (jako „Jen aktivní“), `status=all` všechna
- vrací vlastní i sdílená vozidla s údaji: SPZ, značka, model, druh, rok výroby, objem motoru, výkon,
  palivo a alternativní palivo, VIN, barva (i barva pro zobrazení), koho je půjčené auto, stav (`active` / `inactive` / `sold` / `returned`), role uživatele,
  vlastník, tachometr, tankovaná paliva, průměrná spotřeba podle druhu paliva, rozměry pneumatik, nákup
  a prodej, dálniční známka, poslední půjčení, datum posledního záznamu, poznámka z údajů vozidla
  a poznámky k vozidlu v čase (od nejnovější)

## Nasazení na server

GitHub Actions (`.github/workflows/deploy.yml`) po pushi do `main` spustí testy a pokud projdou,
přes SSH aktualizuje kód na serveru, nainstaluje závislosti, **provede migrace** a restartuje službu.

Na serveru je potřeba v `.env` doplnit:
- `SECRET_KEY` – jinak budou uživatelé po každém restartu odhlášeni
- `SESSION_HTTPS_ONLY=true`, pokud aplikace běží za HTTPS (adresa kalendáře pak začíná `https://`)
- volitelně `ATTACHMENTS_DIR` (výchozí `data/attachments` v adresáři aplikace – nasazení ho nemaže, je mimo
  git) a `ATTACHMENT_MAX_MB`; adresář příloh zahrňte do zálohy
- reverzní proxy musí propustit nahrávání příloh – nginx má výchozí limit 1 MB, nastavte např.
  `client_max_body_size 25m;`

Aplikace naslouchá na `WEB_HOST:WEB_PORT` (výchozí 127.0.0.1:8000) a počítá s reverzní proxy
(např. nginx) před sebou. Pro kontrolu dostupnosti slouží `/healthz`.

## Struktura projektu

```
app/
  models/        SQLAlchemy modely
  services/      obchodní logika (sdílí web i konzole)
  web/
    main.py      FastAPI aplikace, middleware, obsluha chyb
    routers/     stránky podle oblastí (auth, vozidla, tankování, servis…)
    templates/   Jinja2 šablony
    static/      CSS, JS, ikony, PWA manifest a service worker
  migrations/    Alembic migrace
  cli/           konzolová aplikace
  manage.py      správcovské příkazy
  run_web.py     spuštění webu
tests/           pytest (běží proti SQLite v paměti)
```

## Testy

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Testy nikdy nesahají na databázi z `.env` ani na ČNB (kurz je podvržen).

## Backlog

- údaje z velkého TP přes API Datové kostky (vyžaduje registraci API klíče)
- ověření platnosti dálniční známky přímo u eDálnic (až bude veřejné API)
- e-mailové / push notifikace upomínek
- obnova zapomenutého hesla e-mailem
- import tankování z CSV (např. z jiných aplikací)
