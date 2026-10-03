# Request to OLX

> Historical record. Current product identity is Cookie Fresh. PROJECT_CONTEXT.md
> supersedes this document; the OLX approval/reference gate was removed on 2026-10-02.

Status: **accepted by the official OLX Kazakhstan Help Center form on 2026-09-08; awaiting written response**.

> Post-submission note (2026-09-28; not part of the message that was sent): the request below
> proposed one category/search page per 15-minute run. New multi-city or summary-ranking product
> work must not silently expand that submitted search-page envelope. Until OLX explicitly allows
> otherwise, optional cities must be rotated one search/city per run; ranking only chooses which
> detail pages to open inside the existing cap.

The request was sent to `support-partner-api@olx.com`, the address published in the OLX
Developer Portal terms, but Gmail returned it because the mailbox does not exist. The current
official contact page requires signing in with an OLX account before contacting API Technical
Support: <https://developer.olx.kz/contact>.

The same request was then submitted through the official OLX Kazakhstan Help Center contact
form at <https://help.olx.kz/olxkzhelp/s/contactsupport?language=ru>. The form displayed
`Обращение принято!`; no files were attached. Broad Developer Portal OAuth access to profile,
adverts, and messages was not granted.

Subject: Request for approval — personal rate-limited monitoring of public laptop listings on OLX.kz

Здравствуйте.

Я разрабатываю AI Laptop Hunter — локальное приложение для одного пользователя Windows. Оно
помогает находить выгодные публичные объявления о ноутбуках на OLX.kz. Приложение не размещает
объявления, не пишет продавцам, не совершает покупки и не получает контактные данные.

В FAQ Портала разработчиков указано, что официальный API не позволяет читать объявления
других пользователей. Поэтому прошу подтвердить, допускается ли следующий способ работы либо
существует ли подходящий партнёрский API/фид для этой задачи:

- отдельный видимый профиль Google Chrome с приватным Manifest V3 расширением;
- одна страница категории «Ноутбуки» раз в 15 минут;
- не более 10 новых или изменённых карточек объявления за один цикл;
- пауза не менее 10 секунд между переходами, один компьютер и один IP;
- остановка без обхода при CAPTCHA, 403/429, запросе входа или ограничении доступа;
- чтение только публичных полей: ID объявления, ссылка, заголовок, цена, город/дата,
  описание и публичные фотографии с OLX CDN;
- отсутствие сбора телефонов, сообщений, cookie, учётных данных и автоматических контактов с
  продавцами.

Также прошу письменно уточнить:

1. Разрешён ли такой браузерный мониторинг публичных объявлений для личного использования?
2. Какой максимальный интервал/лимит переходов и повторных попыток следует соблюдать?
3. Разрешено ли временно скачивать публичные фотографии для локального OCR с немедленным
   удалением исходных файлов?
4. Разрешено ли хранить заголовок, описание, URL объявления и URL фотографий до 90 дней, а
   затем оставлять только хеши, извлечённые характеристики, историю цен и даты наблюдений?
5. Требуется ли отдельная учётная запись, регистрация приложения, идентификатор клиента или
   иная маркировка запросов?
6. Есть ли разрешённый API, партнёрский фид или программа доступа к публичным объявлениям
   других продавцов?

Автоматический сбор в приложении отключён до получения вашего ответа и внедрения указанных
вами ограничений.

Спасибо.