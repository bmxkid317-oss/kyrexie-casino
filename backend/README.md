# Kyrexie Casino API

Simple hosted API for:
- player registration (address + token)
- balance lookup
- coin transfer by address
- admin user list + edit coins

## Local run

```bash
cd backend
pip install -r requirements.txt
set ADMIN_KEY=your_secret_admin_key
uvicorn app:app --reload --port 8000
```

Health check:
- `GET http://127.0.0.1:8000/health`

## Deploy to Render

1. Push this project to GitHub.
2. In Render: **New +** -> **Blueprint**.
3. Select your repo. Render reads `backend/render.yaml`.
4. Set `ADMIN_KEY` to a long random string.
5. Deploy.

## API quick test

### Register player
`POST /register`

### Get your balance
`GET /me` with header:
- `X-Player-Token: <token>`

### Transfer coins
`POST /transfer` with header:
- `X-Player-Token: <token>`

Body:
```json
{ "to_address": "KYX-...", "amount": 50 }
```

### Admin list users
`GET /admin/users` with header:
- `X-Admin-Key: <ADMIN_KEY>`

### Admin set coins
`PATCH /admin/users/{address}/coins` with header:
- `X-Admin-Key: <ADMIN_KEY>`

Body:
```json
{ "coins": 10000 }
```
