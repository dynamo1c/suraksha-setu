# Self-hosted GraphHopper routing engine for Suraksha Setu.
# The Chennai map (data/osm/chennai.osm.pbf) is mounted at /data; the built
# routing graph is kept in a Docker volume so restarts are fast.
FROM eclipse-temurin:21-jre
ARG GH_VERSION=11.1
WORKDIR /gh
ADD https://github.com/graphhopper/graphhopper/releases/download/${GH_VERSION}/graphhopper-web-${GH_VERSION}.jar /gh/graphhopper-web.jar
COPY config.yml /gh/config.yml
EXPOSE 8989
# JAVA_OPTS comes from docker-compose (heap size depends on the map: ~10 GB for South India + Odisha + Assam).
ENV JAVA_OPTS="-Xms512m -Xmx2g"
CMD ["sh", "-c", "exec java $JAVA_OPTS -jar /gh/graphhopper-web.jar server /gh/config.yml"]
