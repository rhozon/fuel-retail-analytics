"""Databricks task 2: weekly state retail prices and municipality-week dispersion (gold)."""
import sys

from pyspark.sql import SparkSession, functions as F

catalog, schema = sys.argv[1:3]
spark = SparkSession.builder.getOrCreate()
s = spark.table(f"{catalog}.{schema}.silver_stations").where(F.col("product") == "GASOLINA")
s = s.withColumn("week", F.next_day(F.date_sub("date", 1), "Sat"))
(s.groupBy("state", "week").agg(F.avg("price").alias("retail"), F.count("*").alias("stations"))
 .write.format("delta").mode("overwrite").saveAsTable(f"{catalog}.{schema}.gold_weekly_retail"))
(s.groupBy("state", "municipality", "week")
 .agg((F.stddev("price") / F.avg("price")).alias("cv"), F.count("*").alias("n"))
 .where(F.col("n") >= 5)
 .write.format("delta").mode("overwrite").saveAsTable(f"{catalog}.{schema}.gold_dispersion"))
