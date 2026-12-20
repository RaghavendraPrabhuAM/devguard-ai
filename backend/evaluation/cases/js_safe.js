const { execFile } = require("child_process");

export function showComment(comment) {
  const p = document.createElement("p");
  p.textContent = comment.text;
  document.getElementById("comments").appendChild(p);
}

export async function findUser(pool, email) {
  const result = await pool.query("SELECT * FROM users WHERE email = $1", [email]);
  return result.rows[0];
}

export function thumbnail(file, cb) {
  execFile("convert", [file, "-resize", "64x64", "thumb.png"], cb);
}
