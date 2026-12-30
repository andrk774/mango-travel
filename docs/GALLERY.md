# Mango Travel 0.2.1 · интерфейс

[Вернуться к проекту](../README.md) · [Запуск в Docker](../README.md#quick-start)

**56 снимков с демонстрационными данными.** Для просмотра в полном размере нажмите на любой снимок. Среди мобильных примеров есть крупные планы отдельных карточек.

[Выбор тура](#выбор-путешествия) · [Сравнение](#mango-compare) · [Заявка](#заявка-и-документы) · [Сервис поездки](#сервис-поездки) · [Ваучер](#ваучер-без-сети) · [Сотрудникам](#рабочее-место-сотрудника) · [На телефоне](#на-телефоне)

[![Главная страница с поиском туров и популярными направлениями](screenshots/desktop.png)](screenshots/desktop.png)

## Выбор путешествия

В каталоге можно подобрать тур по условиям поездки, сохранить интересные варианты и сравнить их.

| Каталог и фильтры | Подбор по пожеланиям |
|:---:|:---:|
| [![Каталог и фильтры](screenshots/catalog.png)](screenshots/catalog.png) | [![Подбор по пожеланиям](screenshots/match.png)](screenshots/match.png) |

| Сохранённые туры | Сравнение вариантов |
|:---:|:---:|
| [![Сохранённые туры](screenshots/favorites.png)](screenshots/favorites.png) | [![Сравнение вариантов](screenshots/compare.png)](screenshots/compare.png) |

| Карточка тура и выбор даты | Маршрут и остановки |
|:---:|:---:|
| [![Карточка тура и выбор даты](screenshots/tour.png)](screenshots/tour.png) | [![Маршрут и остановки](screenshots/route.png)](screenshots/route.png) |

## Mango Compare

Сравните минимальную стоимость поездки для одной группы в разных турах. В первом примере едут три человека, во втором — четыре. Кнопка с суммой открывает подходящий заезд. [Подробнее о сравнении](COMPARE.md)

| Три туриста · компьютер | Три туриста · телефон |
|:---:|:---:|
| [<img src="screenshots/travel-compare.png" width="570" alt="Три туриста · компьютер">](screenshots/travel-compare.png) | [<img src="screenshots/travel-compare-mobile.png" width="214" alt="Три туриста · телефон">](screenshots/travel-compare-mobile.png) |

| Четыре туриста · компьютер | Четыре туриста · телефон |
|:---:|:---:|
| [<img src="screenshots/trip/compare-group-desktop.png" width="570" alt="Четыре туриста · компьютер">](screenshots/trip/compare-group-desktop.png) | [<img src="screenshots/trip/compare-group-mobile.png" width="214" alt="Четыре туриста · телефон">](screenshots/trip/compare-group-mobile.png) |

Если цена заезда изменилась, турист видит прежнюю и новую суммы. Для отправки заявки нужно согласиться с новой ценой. Расчёт страховки через Mango Bank в деморежиме учебный.

| Календарь | Изменение цены | Выбор страховки |
|:---:|:---:|:---:|
| [<img src="screenshots/travel-calendar.png" width="260" alt="Календарь">](screenshots/travel-calendar.png) | [<img src="screenshots/trip/price-change-mobile.png" width="260" alt="Изменение цены">](screenshots/trip/price-change-mobile.png) | [<img src="screenshots/travel-insurance.png" width="260" alt="Выбор страховки">](screenshots/travel-insurance.png) |

**Подтверждение новой суммы**

[<img src="screenshots/trip/price-accept-desktop.png" width="590" alt="Форма заявки с подтверждением новой цены тура">](screenshots/trip/price-accept-desktop.png)

## Заявка и документы

Пример поездки в Каппадокию для трёх туристов. После подтверждения менеджером документ можно открыть из личного кабинета.

| Форма заявки | Номер принятой заявки |
|:---:|:---:|
| [![Форма заявки](screenshots/booking.png)](screenshots/booking.png) | [![Номер принятой заявки](screenshots/success.png)](screenshots/success.png) |

| Подтверждённая поездка | Программа поездки для печати |
|:---:|:---:|
| [![Подтверждённая поездка](screenshots/account.png)](screenshots/account.png) | [![Программа поездки для печати](screenshots/document.png)](screenshots/document.png) |

## Сервис поездки

После подтверждения брони турист может открыть документы и найти встречающего. Сотруднику доступны сверка сумм и согласование изменений. [Как проверить оба кабинета](TRIP_SERVICE.md)

| Кабинет туриста | Панель сотрудника |
|:---:|:---:|
| [<img src="screenshots/trip/service-overview-desktop.png" width="420" alt="Кабинет туриста">](screenshots/trip/service-overview-desktop.png) | [<img src="screenshots/trip/service-agency-desktop.png" width="420" alt="Панель сотрудника">](screenshots/trip/service-agency-desktop.png) |

| Бронь и расчёты туриста | Работа с поставщиками |
|:---:|:---:|
| [<img src="screenshots/trip/booking-traveller-desktop.png" width="420" alt="Бронь и расчёты туриста">](screenshots/trip/booking-traveller-desktop.png) | [<img src="screenshots/trip/booking-agent-desktop.png" width="420" alt="Работа с поставщиками">](screenshots/trip/booking-agent-desktop.png) |

### Учебный резерв

Пример для двух туристов. Из резерва 149 800 ₽ вычли 3 500 ₽ за отменённую экскурсию. Сотрудник проверил расчёт, в кабинете туриста отобразился итог 146 300 ₽. [Как работает учебный резерв](TRIP_OPTIONS.md)

| Выбор резерва | Сверка сотрудником | Результат для туриста |
|:---:|:---:|:---:|
| [<img src="screenshots/trip/reservation-mobile.png" width="260" alt="Выбор резерва">](screenshots/trip/reservation-mobile.png) | [<img src="screenshots/trip/settle-review-mobile.png" width="260" alt="Сверка сотрудником">](screenshots/trip/settle-review-mobile.png) | [<img src="screenshots/trip/settled-mobile.png" width="260" alt="Результат для туриста">](screenshots/trip/settled-mobile.png) |

### Изменение рейса

Сотрудник проверяет номер рейса и время вылета по фрагменту письма. Турист видит оба варианта и может принять перенос или отклонить его.

| Проверка сотрудником | Решение туриста |
|:---:|:---:|
| [<img src="screenshots/trip/flight-source-mobile.png" width="350" alt="Проверка сотрудником">](screenshots/trip/flight-source-mobile.png) | [<img src="screenshots/trip/flight-decision-mobile.png" width="350" alt="Решение туриста">](screenshots/trip/flight-decision-mobile.png) |

### Пауза домашнего интернета

Турист готовит текст для оператора. Если он согласовал перенос вылета, приложение предлагает пересмотреть даты. Обращение оператору турист отправляет сам.

| Условия паузы | Текст для оператора | Перепроверка дат |
|:---:|:---:|:---:|
| [<img src="screenshots/trip/pause-form-mobile.png" width="260" alt="Условия паузы">](screenshots/trip/pause-form-mobile.png) | [<img src="screenshots/trip/pause-saved-mobile.png" width="260" alt="Текст для оператора">](screenshots/trip/pause-saved-mobile.png) | [<img src="screenshots/trip/pause-recheck-mobile.png" width="260" alt="Перепроверка дат">](screenshots/trip/pause-recheck-mobile.png) |

### Сопровождение

| Передача подбора | Место встречи | Ответ на вопрос |
|:---:|:---:|:---:|
| [<img src="screenshots/trip/operator-mobile.png" width="260" alt="Передача подбора">](screenshots/trip/operator-mobile.png) | [<img src="screenshots/trip/meeting-mobile.png" width="260" alt="Место встречи">](screenshots/trip/meeting-mobile.png) | [<img src="screenshots/trip/urgent-mobile.png" width="260" alt="Ответ на вопрос">](screenshots/trip/urgent-mobile.png) |

### Ваучер без сети

В [разделе документов](TRIP_OPTIONS.md) сохраните копию с отдельным паролем. После отключения сети можно посмотреть маршрут, место встречи и скачать PDF. Время последней сверки помогает понять, когда обновлялись сведения.

| Копия сохранена | Вход без сети | Документы на телефоне |
|:---:|:---:|:---:|
| [<img src="screenshots/trip/offline-saved-mobile.png" width="260" alt="Копия сохранена">](screenshots/trip/offline-saved-mobile.png) | [<img src="screenshots/trip/vault-locked-mobile.png" width="260" alt="Вход без сети">](screenshots/trip/vault-locked-mobile.png) | [<img src="screenshots/trip/voucher-mobile.png" width="260" alt="Документы на телефоне">](screenshots/trip/voucher-mobile.png) |

**Ваучер на компьютере**

[<img src="screenshots/trip/voucher-desktop.png" width="820" alt="Открытый ваучер и информация о встрече без подключения к сети">](screenshots/trip/voucher-desktop.png)

## Рабочее место сотрудника

Здесь менеджер назначает ответственного, выбирает статус заявки и учитывает расходы. В аналитике показаны результаты одной тестовой брони.

| Очередь заявок | Статус, расходы и следующий контакт |
|:---:|:---:|
| [![Очередь заявок](screenshots/admin.png)](screenshots/admin.png) | [![Статус, расходы и следующий контакт](screenshots/crm.png)](screenshots/crm.png) |

| Управление каталогом | Создание тура и выбор обложки |
|:---:|:---:|
| [![Управление каталогом](screenshots/editor.png)](screenshots/editor.png) | [![Создание тура и выбор обложки](screenshots/new-tour.png)](screenshots/new-tour.png) |

| Прайсы и обслуживание | Спрос и расчётная маржа |
|:---:|:---:|
| [![Прайсы и обслуживание](screenshots/suppliers.png)](screenshots/suppliers.png) | [![Спрос и расчётная маржа](screenshots/analytics.png)](screenshots/analytics.png) |

### Контроль и аналитика

На телефоне и компьютере доступны [контроль выездов](OPERATIONS.md), [сверка и прогноз](ANALYTICS_OPS.md) и [аналитика](ANALYTICS.md). Нажмите на снимок, чтобы изучить таблицы в полном размере.

| Выезды и контроль · компьютер | Телефон |
|:---:|:---:|
| [<img src="screenshots/agency-1190.png" width="575" alt="Выезды и контроль · компьютер">](screenshots/agency-1190.png) | [<img src="screenshots/agency-390.png" width="200" alt="Телефон">](screenshots/agency-390.png) |

| Сверка и прогноз · компьютер | Телефон |
|:---:|:---:|
| [<img src="screenshots/checks-1190.png" width="575" alt="Сверка и прогноз · компьютер">](screenshots/checks-1190.png) | [<img src="screenshots/checks-390.png" width="120" alt="Телефон">](screenshots/checks-390.png) |

| Выручка и план · компьютер | Спрос · телефон |
|:---:|:---:|
| [<img src="screenshots/revenue-1280.png" width="575" alt="Выручка и план · компьютер">](screenshots/revenue-1280.png) | [<img src="screenshots/metrics-390.png" width="200" alt="Спрос · телефон">](screenshots/metrics-390.png) |

## На телефоне

Поиск и отправка заявки в мобильной вёрстке Chromium при ширине экрана 390 пикселей.

| Главная | Направление | Даты заезда |
|:---:|:---:|:---:|
| [![Главная](screenshots/mobile.png)](screenshots/mobile.png) | [![Направление](screenshots/destination.png)](screenshots/destination.png) | [![Даты заезда](screenshots/calendar.png)](screenshots/calendar.png) |

| Туристы | Карточка тура | Мои заявки |
|:---:|:---:|:---:|
| [![Туристы](screenshots/guests.png)](screenshots/guests.png) | [![Карточка тура](screenshots/mobile-tour.png)](screenshots/mobile-tour.png) | [![Мои заявки](screenshots/mobile-account.png)](screenshots/mobile-account.png) |
