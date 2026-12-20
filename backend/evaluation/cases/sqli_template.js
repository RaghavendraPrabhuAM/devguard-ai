export async function findUser(pool, email) {
  const result = await pool.query(`SELECT * FROM users WHERE email = '${email}'`);
  return result.rows[0];
}
