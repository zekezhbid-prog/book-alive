import type { Lang } from '../i18n'

export interface Slide {
  title: string
  points: string[]
  // What the gold frame on the screenshot shows.
  shot: string
}

export interface GuideText {
  slides: Slide[]
  back: string
  next: string
  of: string
  toLogin: string
}

// Long prose, so it lives here rather than in the shared dictionaries. One topic per slide,
// what is inside and how to use it (owner's notes 03.12, item 145). Screenshots are taken
// from the demo book, one set per language: `public/guide/<lang>-<n>.jpg` (see
// docs/decisions.md, 02.12 and 05.12, how to retake them).
export const GUIDE: Record<Lang, GuideText> = {
  ru: {
    slides: [
      {
        title: 'Lorebook — справочник по вашей книге',
        points: [
          'Главы, персонажи, локации, предметы и сцены книги в одном месте; каждый факт — с цитатой, которая открывает это место в тексте.',
          'Два режима: «Писатель» — редактор глав с версиями и проверками; «Иллюстратор» — референсы, картинки, сцены и промпты для видео.',
          'ИИ работает только по вашей кнопке. Проекты видны только в вашем аккаунте, книги никуда не публикуются.',
        ],
        shot: 'Вверху справа — переключатель «Писатель / Иллюстратор»: он меняет набор разделов.',
      },
      {
        title: 'Как начать',
        points: [
          'Нажмите «Новый проект»: загрузите книгу (TXT, EPUB, FB2, DOCX, PDF) или начните с чистого листа.',
          'Книга сама делится на главы, без ИИ. Границы глав можно поправить вручную.',
          'В Настройках, раздел «Подключения», добавьте сервис ИИ (адрес и ключ) и выберите модели для задач: поиск по книге, чат, промпты, картинки, видео.',
          'Проекты, Настройки и эта Справка всегда под рукой: значок аккаунта справа вверху. Эмблема Lorebook слева ведёт к проектам.',
        ],
        shot: 'Кнопка «Новый проект».',
      },
      {
        title: 'Персонажи, локации, предметы',
        points: [
          'Слева — список раздела, справа — плитки карточек. Число у имени — в скольких главах он встречается.',
          '«Найти в книге»: ИИ читает выбранные главы и собирает карточки с цитатами. Поиск можно остановить — найденное останется.',
          '«Добавить вручную»: имя и пара слов, карточка появится сразу.',
          'Карточки можно объединять и разделять; ✕ возвращает туда, откуда карточку открыли.',
        ],
        shot: 'Две плитки сверху: добавить вручную и найти в книге.',
      },
      {
        title: 'Что внутри карточки',
        points: [
          'Сверху — референсы: картинки героя, места или предмета, по ним рисуются все изображения книги (режим иллюстратора).',
          '«Общее описание» — короткий портрет. Карандаш у заголовка: напишите своё, оно покажется вместо описания модели.',
          '«Внешний вид» и «Характер» собраны из текста; «Факты из текста, с цитатами» — каждое утверждение с цитатой, клик открывает место в книге.',
          '«Облик по главам» — как менялся вид от главы к главе. Значки вверху: справка, обновить карточку, скачать, удалить.',
        ],
        shot: 'Референсы и разделы карточки.',
      },
      {
        title: 'Референсы: окно и добавление',
        points: [
          '«Добавить референс» (или карандаш, когда картинки уже есть) открывает окно референсов карточки.',
          'Готовые виды одним нажатием: лицо анфас, 3/4, в профиль; рост спереди, сбоку, сзади. Или опишите свой вид словами — текстом или голосом.',
          'В поле внизу: модель рисования для этого окна (если их несколько), скрепка — загрузить свою картинку, формат кадра, микрофон, отправка.',
          'Нарисованное можно поправить следующим сообщением. Референсы потом сами идут в сцены и в «Изображения».',
        ],
        shot: 'Окно референсов: готовые виды одним нажатием.',
      },
      {
        title: 'Редактор глав',
        points: [
          'Пишите прямо в главе: текст сохраняется сам, вверху — число знаков и «Сохранено».',
          'Слева — список глав и «Добавить главу»; границы глав можно поправить вручную.',
          '«Чат по книге» внизу справа отвечает только по тексту книги и ссылается на места.',
          'У загруженной готовой книги текст только для чтения, без версий.',
        ],
        shot: 'Глава в редакторе.',
      },
      {
        title: 'Чек-лист и проверки',
        points: [
          '«Чек-лист» в верхнем меню открывает панель проверок рядом с текстом.',
          'Группы: «Орфография и оформление», «Стиль», «Противоречия» (сверка фактов карточек по всей книге), «Цифры по главам» — без ИИ: где глава тяжелее, длиннее или разговорнее. Пункты со звёздочками тратят токены ИИ.',
          'Каждое замечание — с вариантом «Как лучше» и кнопкой «Открыть место». Книгу меняет только «Исправить оформление» (кавычки, тире, многоточия, пробелы), текст до правки сохраняется в версии.',
          '«Бета-читатель» — живой отзыв о главе: знает героев по карточкам, но не видит следующих глав.',
        ],
        shot: 'Панель «Чек-лист» рядом с главой.',
      },
      {
        title: 'Версии',
        points: [
          '«Версии» — снимки всей книги. Точка у пункта меню значит, что есть незафиксированные изменения.',
          'Видно, что поменялось после последней версии: текст глав, новые, удалённые и переименованные главы, порядок.',
          '«Зафиксировать версию» — с подписью по желанию; в «Истории» — все версии.',
          'Нажмите на версию в списке, чтобы перейти на неё; незафиксированные правки сохраняются отдельной версией, ничего не пропадает.',
        ],
        shot: 'Панель «Версии» рядом с главой.',
      },
      {
        title: 'Стиль и раздел «Изображения»',
        points: [
          'Стиль проекта — в Настройках, раздел «Изображения»: все картинки рисуются в нём. Можно описать свой стиль и приложить образцы скрепкой.',
          'Картинки другого стиля остаются, но в референсы не предлагаются.',
          '«Изображения»: первая плитка — новая картинка. Опишите, что нарисовать, или нажмите книгу и выберите момент из главы.',
          'Под промптом — референсы каждого персонажа: ✕ убирает, «+» выбирает из его картинок. Готовую картинку правят следующим сообщением.',
        ],
        shot: 'Настройки → Изображения: стиль проекта.',
      },
      {
        title: 'Сцены и эпизоды',
        points: [
          'Две плитки сверху: отметить сцену вручную (выделите кусок текста главы) или разбить главу на сцены с ИИ.',
          'ИИ предлагает моменты главы и собирает связанные сцены в эпизоды.',
          'Слева — сцены по главам; галочка — у сцены готов промпт для видео.',
          'Карточка эпизода: общие референсы (кто есть в нескольких его сценах), сцены и текст эпизода; значок скачивания — весь эпизод для видеосервиса.',
        ],
        shot: 'Сцены: отметить вручную или разбить главу с ИИ.',
      },
      {
        title: 'Внутри сцены: референсы',
        points: [
          'Сверху — исходный текст и текст сцены (карандаш соберёт его по книге).',
          '«Референсы»: рамка у каждого, у кого есть картинки. Стрелки листают, галочка в углу берёт картинку в видео, у имени — «сколько из скольких».',
          '«Не хватает референсов: …» — имена-ссылки: нажатие открывает окно референсов этого персонажа, чтобы нарисовать или загрузить.',
          'Две стрелки у заголовка заново находят карточки и картинки сцены, без ИИ.',
        ],
        shot: 'Ссылки «Не хватает референсов» ведут в окно референсов.',
      },
      {
        title: 'Промпт для видео, первый кадр, архив',
        points: [
          'В диалоге сцены «Собрать промпт видео»: ИИ пишет промпт по сцене и отмеченным референсам; пожелания — следующим сообщением.',
          'Итоговый промпт стоит над диалогом и всегда совпадает с последним в диалоге; RU / EN переключают язык, «Изменить» — поправить словами.',
          '«Первый кадр» рисует стартовую картинку видео; можно загрузить свою скрепкой.',
          '«Скачать архив для видеосервиса» — промпт, план кадров и референсы одним архивом.',
        ],
        shot: 'Итоговый промпт над диалогом сцены.',
      },
    ],
    back: 'Назад',
    next: 'Дальше',
    of: '{n} из {total}',
    toLogin: 'Войти',
  },
  by: {
    slides: [
      {
        title: 'Lorebook — даведнік па вашай кнізе',
        points: [
          'Раздзелы, персанажы, лакацыі, рэчы і сцэны кнігі ў адным месцы; кожны факт — з цытатай, якая адкрывае гэтае месца ў тэксце.',
          'Два рэжымы: «Пісьменнік» — рэдактар раздзелаў з версіямі і праверкамі; «Ілюстратар» — рэферэнсы, малюнкі, сцэны і промпты для відэа.',
          'ШІ працуе толькі па вашай кнопцы. Праекты бачныя толькі ў вашым акаўнце, кнігі нікуды не публікуюцца.',
        ],
        shot: 'Уверсе справа — пераключальнік «Пісьменнік / Ілюстратар»: ён мяняе набор частак.',
      },
      {
        title: 'Як пачаць',
        points: [
          'Націсніце «Новы праект»: загрузіце кнігу (TXT, EPUB, FB2, DOCX, PDF) або пачніце з чыстага аркуша.',
          'Кніга сама дзеліцца на раздзелы, без ШІ. Межы раздзелаў можна паправіць уручную.',
          'У Наладах, частка «Падключэнні», дадайце сэрвіс ШІ (адрас і ключ) і абярыце мадэлі для задач: пошук па кнізе, чат, промпты, малюнкі, відэа.',
          'Праекты, Налады і гэта Даведка заўсёды пад рукой: значок акаўнта справа ўверсе. Эмблема Lorebook злева вядзе да праектаў.',
        ],
        shot: 'Кнопка «Новы праект».',
      },
      {
        title: 'Персанажы, лакацыі, рэчы',
        points: [
          'Злева — спіс часткі, справа — пліткі картак. Лік ля імя — у колькіх раздзелах ён сустракаецца.',
          '«Знайсці ў кнізе»: ШІ чытае выбраныя раздзелы і збірае карткі з цытатамі. Пошук можна спыніць — знойдзенае застанецца.',
          '«Дадаць уручную»: імя і пара слоў, картка з’явіцца адразу.',
          'Карткі можна аб’ядноўваць і раздзяляць; ✕ вяртае туды, адкуль картку адкрылі.',
        ],
        shot: 'Дзве пліткі зверху: дадаць уручную і знайсці ў кнізе.',
      },
      {
        title: 'Што ўнутры карткі',
        points: [
          'Зверху — рэферэнсы: малюнкі героя, месца або рэчы, па іх малююцца ўсе выявы кнігі (рэжым ілюстратара).',
          '«Агульнае апісанне» — кароткі партрэт. Аловак ля загалоўка: напішыце сваё, яно пакажацца замест апісання мадэлі.',
          '«Знешні выгляд» і «Характар» сабраныя з тэксту; «Факты з тэксту, з цытатамі» — кожнае сцвярджэнне з цытатай, клік адкрывае месца ў кнізе.',
          '«Выгляд па раздзелах» — як мяняўся выгляд ад раздзела да раздзела. Значкі ўверсе: даведка, абнавіць картку, спампаваць, выдаліць.',
        ],
        shot: 'Рэферэнсы і часткі карткі.',
      },
      {
        title: 'Рэферэнсы: акно і даданне',
        points: [
          '«Дадаць рэферэнс» (або аловак, калі малюнкі ўжо ёсць) адкрывае акно рэферэнсаў карткі.',
          'Гатовыя віды адным націскам: твар анфас, 3/4, у профіль; рост спераду, збоку, ззаду. Або апішыце свой від словамі — тэкстам ці голасам.',
          'У полі ўнізе: мадэль малявання для гэтага акна (калі іх некалькі), сашчэпка — загрузіць свой малюнак, фармат кадра, мікрафон, адпраўка.',
          'Намаляванае можна паправіць наступным паведамленнем. Рэферэнсы потым самі ідуць у сцэны і ў «Выявы».',
        ],
        shot: 'Акно рэферэнсаў: гатовыя віды адным націскам.',
      },
      {
        title: 'Рэдактар раздзелаў',
        points: [
          'Пішыце проста ў раздзеле: тэкст захоўваецца сам, уверсе — колькасць знакаў і «Захавана».',
          'Злева — спіс раздзелаў і «Дадаць раздзел»; межы раздзелаў можна паправіць уручную.',
          '«Чат па кнізе» ўнізе справа адказвае толькі па тэксце кнігі і спасылаецца на месцы.',
          'У загружанай гатовай кнігі тэкст толькі для чытання, без версій.',
        ],
        shot: 'Раздзел у рэдактары.',
      },
      {
        title: 'Чэк-ліст і праверкі',
        points: [
          '«Чэк-ліст» у верхнім меню адкрывае панэль праверак побач з тэкстам.',
          'Групы: «Правапіс і афармленне», «Стыль», «Супярэчнасці» (звяротка фактаў картак па ўсёй кнізе), «Лічбы па раздзелах» — без ШІ: дзе раздзел цяжэйшы, даўжэйшы ці гаваркі. Пункты з зорачкамі трацяць токены ШІ.',
          'Кожная заўвага — з варыянтам «Як лепш» і кнопкай «Адкрыць месца». Кнігу мяняе толькі «Выправіць афармленне» (двукоссі, працяжнікі, шматкроп’і, прабелы), тэкст да праўкі захоўваецца ў версіі.',
          '«Бэта-чытач» — жывы водгук пра раздзел: ведае герояў па картках, але не бачыць наступных раздзелаў.',
        ],
        shot: 'Панэль «Чэк-ліст» побач з раздзелам.',
      },
      {
        title: 'Версіі',
        points: [
          '«Версіі» — здымкі ўсёй кнігі. Кропка ля пункта меню значыць, што ёсць незафіксаваныя змены.',
          'Відаць, што змянілася пасля апошняй версіі: тэкст раздзелаў, новыя, выдаленыя і перайменаваныя раздзелы, парадак.',
          '«Зафіксаваць версію» — з подпісам па жаданні; у «Гісторыі» — усе версіі.',
          'Націсніце на версію ў спісе, каб перайсці на яе; незафіксаваныя праўкі захоўваюцца асобнай версіяй, нічога не прападае.',
        ],
        shot: 'Панэль «Версіі» побач з раздзелам.',
      },
      {
        title: 'Стыль і частка «Выявы»',
        points: [
          'Стыль праекта — у Наладах, частка «Выявы»: усе малюнкі малююцца ў ім. Можна апісаць свой стыль і прыкласці ўзоры сашчэпкай.',
          'Малюнкі іншага стылю застаюцца, але ў рэферэнсы не прапануюцца.',
          '«Выявы»: першая плітка — новы малюнак. Апішыце, што намаляваць, або націсніце кнігу і абярыце момант з раздзела.',
          'Пад промптам — рэферэнсы кожнага персанажа: ✕ прыбірае, «+» выбірае з яго малюнкаў. Гатовы малюнак правяць наступным паведамленнем.',
        ],
        shot: 'Налады → Выявы: стыль праекта.',
      },
      {
        title: 'Сцэны і эпізоды',
        points: [
          'Дзве пліткі зверху: адзначыць сцэну ўручную (вылучыце кавалак тэксту раздзела) або разбіць раздзел на сцэны з ШІ.',
          'ШІ прапануе моманты раздзела і збірае звязаныя сцэны ў эпізоды.',
          'Злева — сцэны па раздзелах; птушка — у сцэны гатовы промпт для відэа.',
          'Картка эпізода: агульныя рэферэнсы (хто ёсць у некалькіх яго сцэнах), сцэны і тэкст эпізода; значок спампоўкі — увесь эпізод для відэасэрвісу.',
        ],
        shot: 'Сцэны: адзначыць уручную або разбіць раздзел з ШІ.',
      },
      {
        title: 'Унутры сцэны: рэферэнсы',
        points: [
          'Зверху — зыходны тэкст і тэкст сцэны (аловак збярэ яго па кнізе).',
          '«Рэферэнсы»: рамка ў кожнага, у каго ёсць малюнкі. Стрэлкі гартаюць, птушка ў куце бярэ малюнак у відэа, ля імя — «колькі з колькіх».',
          '«Не хапае рэферэнсаў: …» — імёны-спасылкі: націск адкрывае акно рэферэнсаў гэтага персанажа, каб намаляваць або загрузіць.',
          'Дзве стрэлкі ля загалоўка зноў знаходзяць карткі і малюнкі сцэны, без ШІ.',
        ],
        shot: 'Спасылкі «Не хапае рэферэнсаў» вядуць у акно рэферэнсаў.',
      },
      {
        title: 'Промпт для відэа, першы кадр, архіў',
        points: [
          'У дыялогу сцэны «Сабраць промпт відэа»: ШІ піша промпт па сцэне і адзначаных рэферэнсах; пажаданні — наступным паведамленнем.',
          'Выніковы промпт стаіць над дыялогам і заўсёды супадае з апошнім у дыялогу; BY / EN пераключаюць мову, «Змяніць» — паправіць словамі.',
          '«Першы кадр» малюе стартавы малюнак відэа; можна загрузіць свой сашчэпкай.',
          '«Спампаваць архіў для відэасэрвісу» — промпт, план кадраў і рэферэнсы адным архівам.',
        ],
        shot: 'Выніковы промпт над дыялогам сцэны.',
      },
    ],
    back: 'Назад',
    next: 'Далей',
    of: '{n} з {total}',
    toLogin: 'Увайсці',
  },
  en: {
    slides: [
      {
        title: 'Lorebook — a guide to your book',
        points: [
          'The book’s chapters, characters, locations, objects and scenes in one place; every fact comes with a quote that opens its place in the text.',
          'Two modes: Writer, a chapter editor with versions and checks; Illustrator, references, pictures, scenes and video prompts.',
          'AI works only when you press its button. Projects are visible only in your account; books are never published anywhere.',
        ],
        shot: 'Top right: the Writer / Illustrator switch changes the set of sections.',
      },
      {
        title: 'How to start',
        points: [
          'Press “New project”: upload a book (TXT, EPUB, FB2, DOCX, PDF) or start from a blank page.',
          'The book is split into chapters by itself, no AI involved. Chapter boundaries can be fixed by hand.',
          'In Settings, the Connections section, add an AI service (address and key) and choose the models for each task: book search, chat, prompts, pictures, video.',
          'Projects, Settings and this Help are always at hand: the account icon top right. The Lorebook mark on the left leads to the projects.',
        ],
        shot: 'The “New project” button.',
      },
      {
        title: 'Characters, locations, objects',
        points: [
          'On the left, the section’s list; on the right, the card tiles. The number by a name is how many chapters it appears in.',
          '“Find in the book”: AI reads the chosen chapters and builds cards with quotes. The search can be stopped; what was found stays.',
          '“Add by hand”: a name and a few words, the card appears at once.',
          'Cards can be merged and split; ✕ takes you back to where you opened the card.',
        ],
        shot: 'The two tiles on top: add by hand and find in the book.',
      },
      {
        title: 'Inside a card',
        points: [
          'On top, the references: pictures of the character, place or object that every picture of the book is drawn from (Illustrator mode).',
          '“General description” is a short portrait. The pencil by the heading lets you write your own; it is shown instead of the model’s.',
          '“Appearance” and “Character” are gathered from the text; “Facts from the text, with quotes” gives every statement a quote, a click opens its place in the book.',
          '“Looks by chapter” shows how the looks changed from chapter to chapter. The icons on top: help, refresh the card, download, delete.',
        ],
        shot: 'The references and the sections of a card.',
      },
      {
        title: 'References: the window and adding them',
        points: [
          '“Add a reference” (or the pencil once there are pictures) opens the card’s references window.',
          'Ready views in one press: face front, 3/4, profile; full length front, side, back. Or describe a view of your own in words, typed or spoken.',
          'In the field below: the drawing model for this window (when there are several), the paperclip to upload a picture of your own, the frame format, the microphone, send.',
          'A drawn picture can be fixed with the next message. References then go to the scenes and to Pictures by themselves.',
        ],
        shot: 'The references window: ready views in one press.',
      },
      {
        title: 'The chapter editor',
        points: [
          'Write right in the chapter: the text saves itself; on top, the character count and “Saved”.',
          'On the left, the list of chapters and “Add chapter”; chapter boundaries can be fixed by hand.',
          '“Chat about the book” at the bottom right answers from the book’s text only and links to the places.',
          'An uploaded finished book is read-only and has no versions.',
        ],
        shot: 'A chapter in the editor.',
      },
      {
        title: 'The checklist and its checks',
        points: [
          '“Checklist” in the top menu opens the checks panel beside the text.',
          'Groups: “Spelling and typesetting”, “Style”, “Contradictions” (the cards’ facts compared across the whole book), “Numbers by chapter”, free and without AI: which chapter is heavier, longer or talkier. Items with stars spend AI tokens.',
          'Every remark comes with “Better” and “Open the place”. Only “Fix typesetting” changes the book (quotes, dashes, ellipses, spaces); the text before it is kept in a version.',
          '“Beta reader” gives a living review of a chapter: it knows the characters from the cards but has not seen later chapters.',
        ],
        shot: 'The Checklist panel beside a chapter.',
      },
      {
        title: 'Versions',
        points: [
          '“Versions” are snapshots of the whole book. A dot by the menu item means there are changes not yet saved as a version.',
          'You see what changed since the last version: chapter text, new, deleted and renamed chapters, their order.',
          '“Commit version”, with a label if you like; “History” lists every version.',
          'Press a version in the list to go to it; uncommitted edits are kept as a version of their own, nothing is lost.',
        ],
        shot: 'The Versions panel beside a chapter.',
      },
      {
        title: 'Style and the Pictures section',
        points: [
          'The project style lives in Settings, the Pictures section: every picture is drawn in it. You can describe a style of your own and attach samples with the paperclip.',
          'Pictures in another style stay but are not offered as references.',
          'Pictures: the first tile is a new picture. Describe what to draw, or press the book and pick a moment from a chapter.',
          'Under the prompt, each character’s references: ✕ removes one, “+” picks from the character’s pictures. A finished picture is fixed with the next message.',
        ],
        shot: 'Settings → Pictures: the project style.',
      },
      {
        title: 'Scenes and episodes',
        points: [
          'The two tiles on top: mark a scene by hand (select a passage of a chapter) or split a chapter into scenes with AI.',
          'AI offers the chapter’s moments and gathers related scenes into episodes.',
          'On the left, the scenes by chapter; a tick means the scene’s video prompt is ready.',
          'An episode card: shared references (who is in several of its scenes), its scenes and its text; the download icon gives the whole episode for a video service.',
        ],
        shot: 'Scenes: mark one by hand or split a chapter with AI.',
      },
      {
        title: 'Inside a scene: references',
        points: [
          'On top, the original text and the scene’s text (the pencil gathers it from the book).',
          '“References”: a frame for everyone who has pictures. Arrows leaf through them, the tick in the corner takes a picture into the video, by the name, “N of M”.',
          '“References missing: …” lists names as links: a press opens that character’s references window to draw or upload one.',
          'The two arrows by the heading find the scene’s cards and pictures again, no AI involved.',
        ],
        shot: 'The “References missing” links lead to the references window.',
      },
      {
        title: 'The video prompt, the first frame, the archive',
        points: [
          'In the scene’s dialogue, “Build the video prompt”: AI writes it from the scene and the ticked references; wishes go in the next message.',
          'The final prompt stands above the dialogue and always matches the latest one in it; “Change” fixes it in words.',
          '“First frame” draws the opening picture of the video; you can upload your own with the paperclip.',
          '“Download the archive for a video service”: the prompt, the shot plan and the references in one archive.',
        ],
        shot: 'The final prompt above the scene’s dialogue.',
      },
    ],
    back: 'Back',
    next: 'Next',
    of: '{n} of {total}',
    toLogin: 'Sign in',
  },
}
