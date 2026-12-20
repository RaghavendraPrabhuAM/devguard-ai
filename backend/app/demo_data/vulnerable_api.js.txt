// Deliberately vulnerable JavaScript for scanner tests. Never run it.
const { exec } = require("child_process");
const jwt = require("jsonwebtoken");

const clientSecret = "9f8e7d6c5b4a39281706f5e4d3c2b1a0";

async function findUser(db, req) {
  return db.query(`SELECT * FROM users WHERE email = '${req.query.email}'`);
}

function convert(req, res) {
  exec(`convert ${req.body.file} out.png`, (err) => res.send(err ? "fail" : "ok"));
}

function render(el, comment) {
  el.innerHTML = comment.body;
}

function readToken(token) {
  return jwt.decode(token);
}

const loadAll = async (db, ids) => {
  const out = [];
  ids.forEach(async (id) => {
    out.push(await db.query("SELECT * FROM items WHERE id = $1", [id]));
  });
  return out;
};

module.exports = { findUser, convert, render, readToken, loadAll, clientSecret };
