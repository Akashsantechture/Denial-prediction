# ----------------------------------standard conversion----------------------

import os
import pandas as pd
from sqlalchemy import create_engine

# 1. Connect locally
engine = create_engine('postgresql://postgres:2004@localhost:5432/Denial-prediction')

print("Fetching data and converting to Parquet...")
# df = pd.read_sql("SELECT * FROM public.denialclaims_features;", engine)
df = pd.read_sql("SELECT *  FROM public.claim_denial_reason_model_v2_clean;", engine)
print("current working directory",os.getcwd())

# 2. Save locally as compressed Parquet
df.to_parquet("claim_denial_reason_model_v2_clean.parquet", index=False)
print("Done! Check your working folder for 'claim_denial_reason_model_v2_clean.parquet'.")


# ------------------------Memory-efficient Parquet conversion------------------------


# import os
# import pandas as pd

# from sqlalchemy import create_engine
# import pyarrow as pa
# import pyarrow.parquet as pq


# # =====================================================
# # CONFIG
# # =====================================================

# DATABASE_URL = (
#     "postgresql://postgres:2004@localhost:5432/Denial-prediction"
# )

# QUERY = """
# SELECT *
# FROM public.claim_activity_denial_model_v3_ccsr;
# """

# OUTPUT_PATH = "ccsr_uae_sd_exp.parquet"

# CHUNK_SIZE = 25000


# # =====================================================
# # DATABASE CONNECTION
# # =====================================================

# engine = create_engine(
#     DATABASE_URL,
#     pool_pre_ping=True
# )

# print("Fetching PostgreSQL data...")
# print("Working directory:", os.getcwd())


# # =====================================================
# # CHUNKED PARQUET EXPORT
# # =====================================================

# parquet_writer = None
# total_rows = 0

# try:
#     with engine.connect().execution_options(
#         stream_results=True,
#         max_row_buffer=CHUNK_SIZE
#     ) as connection:

#         chunks = pd.read_sql_query(
#             QUERY,
#             connection,
#             chunksize=CHUNK_SIZE
#         )

#         for chunk_number, chunk in enumerate(chunks, start=1):

#             table = pa.Table.from_pandas(
#                 chunk,
#                 preserve_index=False
#             )

#             if parquet_writer is None:
#                 parquet_writer = pq.ParquetWriter(
#                     OUTPUT_PATH,
#                     table.schema,
#                     compression="snappy"
#                 )

#             parquet_writer.write_table(table)

#             total_rows += len(chunk)

#             print(
#                 f"Chunk {chunk_number}: "
#                 f"{len(chunk):,} rows | "
#                 f"Total: {total_rows:,}"
#             )

#             del chunk
#             del table

# finally:
#     if parquet_writer is not None:
#         parquet_writer.close()

#     engine.dispose()


# # =====================================================
# # COMPLETION
# # =====================================================

# print("\n" + "=" * 55)
# print("PARQUET CONVERSION COMPLETED")
# print("=" * 55)

# print(f"Total rows exported: {total_rows:,}")
# print(f"Output file: {OUTPUT_PATH}")
# print(f"File size: {os.path.getsize(OUTPUT_PATH) / (1024**2):.2f} MB")
