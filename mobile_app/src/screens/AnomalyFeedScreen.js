import React from "react";
import { StyleSheet, Text, TouchableOpacity, View } from "react-native";

function severityColor(severity) {
  const palette = {
    low: "#45f0b1",
    medium: "#ffcc4d",
    high: "#ff8a3d",
    critical: "#ff5d73"
  };
  return palette[severity] || "#57b9ff";
}

export default function AnomalyFeedScreen({ anomalies, nearbyHazards, onRefresh }) {
  return (
    <View style={styles.panel}>
      <View style={styles.header}>
        <Text style={styles.title}>Shared Hazard Feed</Text>
        <TouchableOpacity onPress={onRefresh}>
          <Text style={styles.refresh}>Refresh</Text>
        </TouchableOpacity>
      </View>
      {anomalies.length ? (
        anomalies.map((anomaly) => (
          <View key={anomaly.id} style={styles.card}>
            <View style={[styles.dot, { backgroundColor: severityColor(anomaly.severity) }]} />
            <View style={styles.copy}>
              <Text style={styles.cardTitle}>{anomaly.type.replace("_", " ")}</Text>
              <Text style={styles.meta}>{anomaly.road_name || "Unknown road"} - {anomaly.city || "Unknown city"}</Text>
              <Text style={styles.meta}>Severity: {anomaly.severity} - Confidence: {Math.round(anomaly.confidence * 100)}%</Text>
            </View>
          </View>
        ))
      ) : (
        <Text style={styles.empty}>No unresolved anomalies available.</Text>
      )}
      <View style={styles.alertBox}>
        <Text style={styles.alertTitle}>GPS Alerts</Text>
        <Text style={styles.alertText}>
          {nearbyHazards.length
            ? `${nearbyHazards.length} hazard${nearbyHazards.length === 1 ? "" : "s"} detected within 2 km of your current position.`
            : "No nearby hazards currently detected."}
        </Text>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  panel: {
    backgroundColor: "#101c33",
    borderRadius: 24,
    padding: 18,
    borderWidth: 1,
    borderColor: "#1f335d"
  },
  header: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "center",
    marginBottom: 14
  },
  title: {
    color: "#ffffff",
    fontSize: 20,
    fontWeight: "700"
  },
  refresh: {
    color: "#7dd3fc",
    fontWeight: "600"
  },
  card: {
    flexDirection: "row",
    gap: 12,
    paddingVertical: 12,
    borderBottomWidth: 1,
    borderBottomColor: "#182846"
  },
  dot: {
    width: 12,
    height: 12,
    borderRadius: 999,
    marginTop: 6
  },
  copy: {
    flex: 1
  },
  cardTitle: {
    color: "#ffffff",
    textTransform: "capitalize",
    fontWeight: "600"
  },
  meta: {
    color: "#9ab1d8",
    marginTop: 4
  },
  empty: {
    color: "#9ab1d8"
  },
  alertBox: {
    marginTop: 14,
    padding: 14,
    borderRadius: 18,
    backgroundColor: "#0d1628"
  },
  alertTitle: {
    color: "#ffffff",
    fontWeight: "700"
  },
  alertText: {
    color: "#9ab1d8",
    marginTop: 6
  }
});
