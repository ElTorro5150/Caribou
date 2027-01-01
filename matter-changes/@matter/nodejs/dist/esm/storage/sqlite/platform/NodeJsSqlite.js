/**
 * @license
 * Copyright 2022-2026 Matter.js Authors
 * SPDX-License-Identifier: Apache-2.0
 */
import { Logger } from "@matter/general";
import { DatabaseSync } from "node:sqlite";
const logger = Logger.get("NodeJsSqlite");
function createNodeJsDatabase(path) {
  // Modified by Caribou on 2026-12-29 for Node 24.24.0. Apply before any file-backed SQL.
  const db = new DatabaseSync(path, { allowExtension: false });
  try {
    db.enableDefensive(true);
    db.exec("PRAGMA trusted_schema = OFF");
    if (db.prepare("PRAGMA trusted_schema").get()?.trusted_schema !== 0) {
      throw new Error("Matter database policy unavailable");
    }
  } catch (error) {
    db.close();
    throw error;
  }
  if (path === ":memory:") {
    return db;
  }
  db.exec("PRAGMA journal_mode = WAL");
  db.exec("PRAGMA synchronous = NORMAL");
  return {
    prepare: db.prepare.bind(db),
    exec: db.exec.bind(db),
    close: () => {
      try {
        db.exec("PRAGMA wal_checkpoint(TRUNCATE)");
      } catch (error) {
        logger.warn("WAL checkpoint failed, WAL will be replayed on next open:", error);
      } finally {
        db.close();
      }
    }
  };
}
export {
  createNodeJsDatabase
};
//# sourceMappingURL=NodeJsSqlite.js.map
