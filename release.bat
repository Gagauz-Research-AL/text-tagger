docker build -t text-tagger:latest .

docker image tag text-tagger:latest mypersonaldockeracc/gagauz-volunteer-research-gagauz-text-tagger:0.1-alpha

# docker push mypersonaldockeracc/gagauz-volunteer-research-gagauz-text-tagger:0.1-alpha

docker tag mypersonaldockeracc/gagauz-volunteer-research-gagauz-text-tagger:0.1-alpha europe-central2-docker.pkg.dev/neon-feat-452515-c2/main-repository/gagauz-volunteer-research-gagauz-text-tagger:0.1-alpha

gcloud auth configure-docker europe-central2-docker.pkg.dev

docker push europe-central2-docker.pkg.dev/neon-feat-452515-c2/main-repository/gagauz-volunteer-research-gagauz-text-tagger:0.1-alpha

