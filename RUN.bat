#_ docker build -t text-tagger . && docker run -d -p 8080:8080 text-tagger
docker container rm text-tagger-container
docker build -t text-tagger . && docker run -p 8080:8080 -p 8081:8081 --name text-tagger-container --env-file .env -e BACKLOG_DB=/data/backlog.sqlite3 -e AUTH_DB=/data/auth.sqlite3 -v text-tagger-data:/data text-tagger
