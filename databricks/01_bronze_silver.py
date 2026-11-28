"""Databricks task 1: station files from the raw volume to bronze and silver Delta tables in Unity
Catalog. Same column rules as sql/silver_stations.sql, in Spark SQL."""
import sys

from pyspark.sql import SparkSession, functions as F

raw, catalog, schema = sys.argv[1:4]
spark = SparkSession.builder.getOrCreate()
spark.sql(f"CREATE SCHEMA IF NOT EXISTS {catalog}.{schema}")
bronze = spark.read.option("sep", ";").option("header", True).option("encoding", "ISO-8859-1").csv(f"{raw}/stations/*.csv")
bronze.write.format("delta").mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{catalog}.{schema}.bronze_stations")
silver = bronze.select(
    F.trim(F.col("Estado - Sigla")).alias("state"),
    F.upper(F.trim("Municipio")).alias("municipality"),
    F.regexp_replace("CNPJ da Revenda", "[^0-9]", "").alias("cnpj"),
    F.substring(F.regexp_replace("Cep", "[^0-9]", ""), 1, 5).alias("cep5"),
    F.upper(F.trim("Produto")).alias("product"),
    F.to_date("Data da Coleta", "dd/MM/yyyy").alias("date"),
    F.regexp_replace("Valor de Venda", ",", ".").cast("double").alias("price"),
    F.upper(F.trim("Bandeira")).alias("brand"),
).where(F.col("price").between(1, 20))
(silver.withColumn("month", F.date_format("date", "yyyy-MM")).write.format("delta").mode("overwrite")
 .option("overwriteSchema", "true").partitionBy("month").saveAsTable(f"{catalog}.{schema}.silver_stations"))
