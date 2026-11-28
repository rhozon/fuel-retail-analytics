-- Silver: one row per station, product and survey date, from the ANP semestral files.
-- The files are semicolon-separated, Latin-1 or UTF-8 depending on the year, with a decimal comma.
SELECT
    trim("Estado - Sigla")                                         AS state,
    upper(trim("Municipio"))                                       AS municipality,
    regexp_replace("CNPJ da Revenda", '[^0-9]', '', 'g')           AS cnpj,
    substr(regexp_replace(CAST("Cep" AS VARCHAR), '[^0-9]', '', 'g'), 1, 5) AS cep5,
    upper(trim("Produto"))                                         AS product,
    strptime("Data da Coleta", '%d/%m/%Y')::DATE                   AS date,
    CAST(replace(CAST("Valor de Venda" AS VARCHAR), ',', '.') AS DOUBLE) AS price,
    upper(trim("Bandeira"))                                        AS brand
FROM read_csv([{files}], delim = ';', header = true, encoding = 'latin-1', all_varchar = true,
              union_by_name = true, normalize_names = false, ignore_errors = true)
WHERE "Valor de Venda" IS NOT NULL
  AND CAST(replace(CAST("Valor de Venda" AS VARCHAR), ',', '.') AS DOUBLE) BETWEEN 1 AND 20
