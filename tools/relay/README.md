# Посредник Itogo

Для тех, у кого Groq и Deepgram закрыты в сети. Работает на любом сервере с Linux и Python 3.11+, без зависимостей. Пропускает соединения только к `api.groq.com` и `api.deepgram.com` и только по коду доступа. Ключей, звука и текста не видит: внутри сквозной TLS до сервиса. Ничего о соединениях не записывает.

Если сервис закрыл работодатель, нужно его согласие. Правила самих сервисов посредник не отменяет.

## Установка

1. Положите `relay.py` в `/opt/itogo-relay`, `itogo-relay.service` в `/etc/systemd/system`.
2. Создайте пользователя и сертификат:

```bash
useradd --system --no-create-home --shell /usr/sbin/nologin itogo-relay
install -d -m 750 -g itogo-relay /etc/itogo-relay
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 -subj /CN=itogo-relay \
  -keyout /etc/itogo-relay/key.pem -out /etc/itogo-relay/cert.pem
chown root:itogo-relay /etc/itogo-relay/*.pem && chmod 640 /etc/itogo-relay/*.pem
systemctl enable --now itogo-relay
```

## Коды

```bash
python3 /opt/itogo-relay/relay.py add ИМЯ АДРЕС_СЕРВЕРА   # печатается один раз
python3 /opt/itogo-relay/relay.py list
python3 /opt/itogo-relay/relay.py revoke ИМЯ
```

Каждому свой код: его можно отозвать, не трогая остальных. При смене сертификата коды нужно выдать заново.

Код вставляется в Itogo: «Настройки», «Доступы», «Использовать системный прокси». Или собирается установщик, где он уже вписан: `build.ps1 -Access файл_с_кодом`. Такой установщик не выкладывайте в открытый доступ.
