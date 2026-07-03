import React, { useState } from "react";
import { ActivityIndicator, Alert, Image, StyleSheet, Text, TouchableOpacity, View } from "react-native";
import * as ImagePicker from "expo-image-picker";

import { processFrame, saveAnomaly } from "../api/roadguardApi";

export default function DetectionScreen({ userLocation, onSaved }) {
  const [imageDataUrl, setImageDataUrl] = useState("");
  const [annotatedImage, setAnnotatedImage] = useState("");
  const [detections, setDetections] = useState([]);
  const [loading, setLoading] = useState(false);

  async function pickFromGallery() {
    const result = await ImagePicker.launchImageLibraryAsync({
      mediaTypes: ["images"],
      quality: 0.7,
      base64: true
    });

    if (result.canceled) {
      return;
    }

    const asset = result.assets[0];
    setAnnotatedImage("");
    setDetections([]);
    setImageDataUrl(`data:image/jpeg;base64,${asset.base64}`);
  }

  async function captureWithCamera() {
    const permission = await ImagePicker.requestCameraPermissionsAsync();
    if (permission.status !== "granted") {
      Alert.alert("RoadGuard", "Camera permission is required for detection.");
      return;
    }

    const result = await ImagePicker.launchCameraAsync({
      quality: 0.7,
      base64: true,
      cameraType: ImagePicker.CameraType.back
    });

    if (result.canceled) {
      return;
    }

    const asset = result.assets[0];
    setAnnotatedImage("");
    setDetections([]);
    setImageDataUrl(`data:image/jpeg;base64,${asset.base64}`);
  }

  async function detectAndShare() {
    if (!imageDataUrl) {
      Alert.alert("RoadGuard", "Capture or choose an image first.");
      return;
    }

    if (!userLocation) {
      Alert.alert("RoadGuard", "Waiting for GPS location before sharing anomalies.");
      return;
    }

    setLoading(true);
    try {
      const detectionData = await processFrame(imageDataUrl);
      setAnnotatedImage(detectionData.annotated_image);
      setDetections(detectionData.detections || []);

      if (detectionData.has_anomalies) {
        for (const detection of detectionData.detections) {
          await saveAnomaly({
            anomaly_type: detection.type,
            latitude: userLocation.latitude,
            longitude: userLocation.longitude,
            confidence_score: detection.confidence,
            detected_at: new Date().toISOString(),
            image: detectionData.annotated_image,
            source: "mobile_camera_ai",
            sensor_event: "camera_ai",
            notes: detection.detail || "",
            road_name: "RoadGuard Mobile Camera",
            city: "Mobile Network"
          });
        }
        onSaved?.();
      }
    } catch (error) {
      Alert.alert("RoadGuard", error.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <View style={styles.panel}>
      <Text style={styles.title}>Camera Detection</Text>
      <Text style={styles.copy}>Capture a road image, run anomaly detection, and publish hazards to other RoadGuard users in real time.</Text>

      <View style={styles.actions}>
        <TouchableOpacity style={styles.primaryButton} onPress={captureWithCamera}>
          <Text style={styles.buttonText}>Open Camera</Text>
        </TouchableOpacity>
        <TouchableOpacity style={styles.secondaryButton} onPress={pickFromGallery}>
          <Text style={styles.buttonText}>Choose Image</Text>
        </TouchableOpacity>
      </View>

      <TouchableOpacity style={styles.shareButton} onPress={detectAndShare}>
        <Text style={styles.buttonText}>Detect and Share</Text>
      </TouchableOpacity>

      {loading ? <ActivityIndicator color="#7dd3fc" style={styles.loader} /> : null}
      {imageDataUrl ? <Image source={{ uri: imageDataUrl }} style={styles.preview} /> : null}
      {annotatedImage ? <Image source={{ uri: annotatedImage }} style={styles.preview} /> : null}

      {detections.length ? (
        <View style={styles.resultPanel}>
          {detections.map((detection, index) => (
            <Text key={`${detection.type}-${index}`} style={styles.result}>
              {detection.type.replace("_", " ")} - {detection.severity} - {Math.round(detection.confidence * 100)}%
            </Text>
          ))}
        </View>
      ) : null}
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
  title: {
    color: "#ffffff",
    fontSize: 20,
    fontWeight: "700"
  },
  copy: {
    color: "#9ab1d8",
    marginTop: 6,
    marginBottom: 16
  },
  actions: {
    flexDirection: "row",
    gap: 10
  },
  primaryButton: {
    flex: 1,
    paddingVertical: 14,
    borderRadius: 999,
    backgroundColor: "#2c7fff",
    alignItems: "center"
  },
  secondaryButton: {
    flex: 1,
    paddingVertical: 14,
    borderRadius: 999,
    backgroundColor: "#1b2a49",
    alignItems: "center"
  },
  shareButton: {
    marginTop: 12,
    paddingVertical: 14,
    borderRadius: 999,
    backgroundColor: "#17376f",
    alignItems: "center"
  },
  buttonText: {
    color: "#ffffff",
    fontWeight: "700"
  },
  loader: {
    marginTop: 18
  },
  preview: {
    marginTop: 16,
    width: "100%",
    height: 220,
    borderRadius: 18,
    backgroundColor: "#0a1325"
  },
  resultPanel: {
    marginTop: 16,
    padding: 14,
    borderRadius: 18,
    backgroundColor: "#0d1628"
  },
  result: {
    marginTop: 8,
    color: "#dceaff"
  }
});
