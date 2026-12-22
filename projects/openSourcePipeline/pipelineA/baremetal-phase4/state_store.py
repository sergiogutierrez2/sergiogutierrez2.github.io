#!/usr/bin/env python3
import json
from datetime import datetime
from typing import Any, Dict, Optional

import mysql.connector
from mysql.connector import Error


class StateStore:
    def __init__(self, host: str, port: int, database: str, user: str, password: str) -> None:
        self.conn = mysql.connector.connect(
            host=host,
            port=port,
            database=database,
            user=user,
            password=password,
            autocommit=True,
        )

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:
            pass

    def _fetchone(self, query: str, params: tuple = ()) -> Optional[Dict[str, Any]]:
        cur = self.conn.cursor(dictionary=True)
        try:
            cur.execute(query, params)
            return cur.fetchone()
        finally:
            cur.close()

    def _fetchall(self, query: str, params: tuple = ()) -> list[Dict[str, Any]]:
        cur = self.conn.cursor(dictionary=True)
        try:
            cur.execute(query, params)
            return cur.fetchall()
        finally:
            cur.close()

    def _execute(self, query: str, params: tuple = ()) -> None:
        cur = self.conn.cursor()
        try:
            cur.execute(query, params)
        finally:
            cur.close()

    def get_meta(self, key: str) -> Optional[str]:
        row = self._fetchone(
            "SELECT meta_value FROM app_meta WHERE meta_key = %s",
            (key,),
        )
        return row["meta_value"] if row else None

    def set_meta(self, key: str, value: str) -> None:
        self._execute(
            """
            INSERT INTO app_meta (meta_key, meta_value)
            VALUES (%s, %s)
            ON DUPLICATE KEY UPDATE meta_value = VALUES(meta_value)
            """,
            (key, value),
        )

    def get_bootstrap_timestamp(self) -> Optional[datetime]:
        value = self.get_meta("bootstrap_timestamp")
        if not value:
            return None
        return datetime.fromisoformat(value)

    def set_bootstrap_timestamp(self, ts: datetime) -> None:
        self.set_meta("bootstrap_timestamp", ts.isoformat())

    def is_event_processed(self, event_id: str) -> bool:
        row = self._fetchone(
            "SELECT event_id FROM processed_events WHERE event_id = %s",
            (event_id,),
        )
        return row is not None

    def mark_event_processed(
        self,
        event_id: str,
        event_ts: datetime,
        serial_number: Optional[str],
        base_key: Optional[str],
        decision: str,
    ) -> None:
        self._execute(
            """
            INSERT IGNORE INTO processed_events
            (event_id, event_ts, serial_number, base_key, decision)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (event_id, event_ts, serial_number, base_key, decision),
        )

    def get_open_incident(self, base_key: str) -> Optional[Dict[str, Any]]:
        return self._fetchone(
            """
            SELECT *
            FROM open_incidents
            WHERE base_key = %s
            """,
            (base_key,),
        )

    def get_next_sequence(self, base_key: str) -> int:
        row = self._fetchone(
            """
            SELECT COALESCE(MAX(sequence_num), 0) AS max_seq
            FROM ticket_history
            WHERE base_key = %s
            """,
            (base_key,),
        )
        max_seq = int(row["max_seq"]) if row and row["max_seq"] is not None else 0
        return max_seq + 1

    def create_open_incident(self, incident: Dict[str, Any], result: Dict[str, Any]) -> None:
        self._execute(
            """
            INSERT INTO open_incidents
            (
                base_key, sequence_num, correlation_key, serial_number, host_id,
                ip_address, hostname, category, highest_severity,
                first_seen, last_seen, event_count,
                service_now_sys_id, service_now_number
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                sequence_num = VALUES(sequence_num),
                correlation_key = VALUES(correlation_key),
                serial_number = VALUES(serial_number),
                host_id = VALUES(host_id),
                ip_address = VALUES(ip_address),
                hostname = VALUES(hostname),
                category = VALUES(category),
                highest_severity = VALUES(highest_severity),
                first_seen = VALUES(first_seen),
                last_seen = VALUES(last_seen),
                event_count = VALUES(event_count),
                service_now_sys_id = VALUES(service_now_sys_id),
                service_now_number = VALUES(service_now_number)
            """,
            (
                incident["base_key"],
                incident["sequence_num"],
                incident["correlation_key"],
                incident.get("serial_number"),
                incident.get("host_id"),
                incident.get("ip_address"),
                incident.get("hostname"),
                incident.get("category"),
                incident.get("highest_severity"),
                incident.get("first_seen"),
                incident.get("last_seen"),
                incident.get("event_count"),
                result["sys_id"],
                result["number"],
            ),
        )

    def update_open_incident(
        self,
        base_key: str,
        last_seen: datetime,
        highest_severity: str,
        event_count: int,
    ) -> None:
        self._execute(
            """
            UPDATE open_incidents
            SET last_seen = %s,
                highest_severity = %s,
                event_count = %s
            WHERE base_key = %s
            """,
            (last_seen, highest_severity, event_count, base_key),
        )

    def record_ticket_created(self, payload: Dict[str, Any], result: Dict[str, Any]) -> None:
        self._execute(
            """
            INSERT INTO ticket_history
            (
                base_key, sequence_num, correlation_key,
                service_now_sys_id, service_now_number,
                serial_number, host_id, ip_address, hostname,
                category, highest_severity, priority,
                summary, description, log_section,
                first_seen, last_seen, event_count,
                last_action
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON DUPLICATE KEY UPDATE
                service_now_sys_id = VALUES(service_now_sys_id),
                service_now_number = VALUES(service_now_number),
                serial_number = VALUES(serial_number),
                host_id = VALUES(host_id),
                ip_address = VALUES(ip_address),
                hostname = VALUES(hostname),
                category = VALUES(category),
                highest_severity = VALUES(highest_severity),
                priority = VALUES(priority),
                summary = VALUES(summary),
                description = VALUES(description),
                log_section = VALUES(log_section),
                first_seen = VALUES(first_seen),
                last_seen = VALUES(last_seen),
                event_count = VALUES(event_count),
                last_action = VALUES(last_action)
            """,
            (
                payload["base_key"],
                payload["sequence_num"],
                payload["correlation_key"],
                result["sys_id"],
                result["number"],
                payload.get("serial_number"),
                payload.get("host_id"),
                payload.get("ip_address"),
                payload.get("hostname"),
                payload.get("category"),
                payload.get("highest_severity"),
                payload.get("priority"),
                payload.get("summary"),
                payload.get("description"),
                payload.get("log_section"),
                payload.get("first_seen"),
                payload.get("last_seen"),
                payload.get("count"),
                "CREATE",
            ),
        )

    def record_ticket_update(
        self,
        base_key: str,
        last_seen: datetime,
        highest_severity: str,
        event_count: int,
        log_section: str,
    ) -> None:
        self._execute(
            """
            UPDATE ticket_history
            SET last_seen = %s,
                highest_severity = %s,
                event_count = %s,
                log_section = %s,
                last_action = 'UPDATE'
            WHERE base_key = %s
              AND sequence_num = (
                  SELECT sequence_num
                  FROM open_incidents
                  WHERE base_key = %s
              )
            """,
            (last_seen, highest_severity, event_count, log_section, base_key, base_key),
        )