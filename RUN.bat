#_ docker build -t text-tagger . && docker run -d -p 8080:8080 text-tagger
docker container rm text-tagger-container 
docker build -t text-tagger . && docker run -p 8080:8080 --name text-tagger-container -v text-tagger-data:/data -e BACKLOG_DB=/data/backlog.sqlite3 text-tagger
