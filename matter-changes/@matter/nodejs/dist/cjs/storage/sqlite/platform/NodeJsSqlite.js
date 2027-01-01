"use strict";
var __defProp = Object.defineProperty;
var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
var __getOwnPropNames = Object.getOwnPropertyNames;
var __hasOwnProp = Object.prototype.hasOwnProperty;
var __export = (target, all) => {
  for (var name in all)
    __defProp(target, name, { get: all[name], enumerable: true });
};
var __copyProps = (to, from, except, desc) => {
  if (from && typeof from === "object" || typeof from === "function") {
    for (let key of __getOwnPropNames(from))
      if (!__hasOwnProp.call(to, key) && key !== except)
        __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
  }
  return to;
};
var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);
var NodeJsSqlite_exports = {};
__export(NodeJsSqlite_exports, {
  createNodeJsDatabase: () => createNodeJsDatabase
});
module.exports = __toCommonJS(NodeJsSqlite_exports);
var import_general = require("@matter/general");
var import_node_sqlite = require("node:sqlite");
/**
 * @license
 * Copyright 2022-2026 Matter.js Authors
 * SPDX-License-Identifier: Apache-2.0
 */
const logger = import_general.Logger.get("NodeJsSqlite");
function createNodeJsDatabase(path) {
  // Modified by Caribou on 2026-12-29 for Node 24.24.0. Apply before any file-backed SQL.
  const db = new import_node_sqlite.DatabaseSync(path, { allowExtension: false });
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
//# sourceMappingURL=NodeJsSqlite.js.map
